"""Provider webhook receiver: `POST /api/v1/webhooks/{provider}`.

No officer auth. The signature is the authentication: each monitor has its own secret, and a
delivery is accepted only when it verifies against the secret of the monitor it names.

A delivery that is not a change (a heartbeat or run report) is answered with 200 and dropped
before any lookup, so it is not verified; nothing is stored or queued for it.

A change is stored once and never removed. If its investigation cannot be queued the provider
is answered with 503 and sends the event again; a repeat of a stored event queues the job again
until an alert for it exists. The worker ignores a second job with the same key, so queueing
twice is harmless, while queueing never would lose the change.

A stored event is only ever queued again by a delivery signed for a monitor of the same company.
An event id that is already stored for a different company is answered with 200 and dropped.
"""

from __future__ import annotations

import logging
import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from offerkavach.contracts.domain import Job, JobType
from offerkavach.contracts.ports import JobQueue, ProviderError, WebIntelProvider
from offerkavach.db.models import Alert, ChangeEvent, Monitor
from offerkavach.db.session import get_db
from offerkavach.providers.factory import get_provider
from offerkavach.queue.factory import get_queue

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_BODY_BYTES = 1024 * 1024  # change payloads carry diffs and URL lists; 1 MiB is generous

# Used to spend the same verification work when the monitor is unknown, so response time does
# not show whether a monitor id exists.
_DECOY_SECRET = secrets.token_hex(32)


async def read_body(request: Request) -> bytes:
    """The raw request body, refused with 413 once it passes `MAX_BODY_BYTES`."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Body too large")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="Body too large")
        chunks.append(chunk)
    return b"".join(chunks)


def _existing_event(db: Session, provider: str, external_event_id: str) -> ChangeEvent | None:
    return db.scalars(
        select(ChangeEvent).where(
            ChangeEvent.provider == provider,
            ChangeEvent.external_event_id == external_event_id,
        )
    ).first()


@router.post("/{provider}")
def receive_webhook(
    provider: str,
    request: Request,
    body: Annotated[bytes, Depends(read_body)],
    web_provider: Annotated[WebIntelProvider, Depends(get_provider)],
    queue: Annotated[JobQueue, Depends(get_queue)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, str]:
    if provider != web_provider.name:
        raise HTTPException(status_code=404, detail="Unknown provider")
    headers = request.headers

    try:
        notification = web_provider.parse_webhook(headers, body)
    except ProviderError as exc:
        raise HTTPException(status_code=400, detail="Malformed webhook") from exc
    if notification is None:
        return {"status": "ignored"}

    monitor = db.scalars(
        select(Monitor).where(
            Monitor.provider == web_provider.name,
            Monitor.external_id == notification.monitor_external_id,
        )
    ).first()
    secret = monitor.webhook_secret if monitor is not None else None
    verified = web_provider.verify_webhook(headers, body, secret or _DECOY_SECRET)
    if monitor is None or not secret or not verified:
        # one answer for a bad signature and an unknown monitor
        raise HTTPException(status_code=401, detail="Invalid signature")

    if not monitor.active:
        return {"status": "ignored"}  # a delivery that was in flight when we removed the monitor

    external_event_id = notification.external_event_id
    status = "duplicate"
    event = _existing_event(db, web_provider.name, external_event_id)
    if event is None:
        event = ChangeEvent(
            company_id=monitor.company_id,
            monitor_id=monitor.id,
            provider=web_provider.name,
            external_event_id=external_event_id,
            summary=notification.summary,
            url=notification.url,
            detected_at=notification.detected_at or datetime.now(UTC),
            raw=notification.raw,
        )
        db.add(event)
        try:
            db.commit()
            status = "accepted"
        except IntegrityError:
            # the same event arrived twice at once and the other request stored it first
            db.rollback()
            event = _existing_event(db, web_provider.name, external_event_id)
            if event is None:
                raise HTTPException(status_code=503, detail="Try again later") from None

    if event.company_id != monitor.company_id:
        # Event ids are unique per provider, not per monitor, so the stored event can be another
        # company's. The signature only speaks for this monitor's company: it must not set off
        # work for the other one. Answered with 200 because sending it again cannot help.
        logger.error(
            "change %s from monitor %s is already stored for another company; ignored",
            external_event_id,
            monitor.id,
        )
        return {"status": "ignored"}

    key = f"investigate:{event.company_id}:{external_event_id}"
    if status == "duplicate":
        started = db.scalars(select(Alert.id).where(Alert.idempotency_key == key)).first()
        if started is not None:
            return {"status": "duplicate"}
        # No alert yet: the first delivery's job may never have reached the queue. Queue again.

    job = Job(
        type=JobType.INVESTIGATE,
        idempotency_key=key,
        payload={
            "company_id": event.company_id,
            "change_event_id": event.id,
            "reason": "change_detected",
        },
    )
    try:
        queue.enqueue(job)
    except Exception:
        # The event stays. A queue can take a message and still report a failure, so deleting
        # the event here could leave a queued job pointing at nothing. The provider retries on
        # a 5xx, and that retry queues the job again.
        logger.exception("could not enqueue investigate job for change event %s", event.id)
        raise HTTPException(status_code=503, detail="Try again later") from None
    return {"status": status}
