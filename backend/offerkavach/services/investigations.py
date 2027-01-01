"""Saves a finished investigation: evidence, snapshots, backup leads and the alert fields.

Nothing here decides a status. `recompute_company_status` applies the fixed rules to the
stored evidence and the result is copied to `alert.proposed_status`.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from offerkavach.contracts.domain import EvidenceItem, InvestigationResult
from offerkavach.contracts.ports import ObjectStorage, WebIntelProvider
from offerkavach.db.models import Alert, BackupLead, Company, Evidence, Offer, url_key

logger = logging.getLogger(__name__)

StatusRecompute = Callable[..., Any]


def snapshot_key(company_id: str, url: str) -> str:
    """Stable per company and URL, so saving the same page again overwrites one object."""
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
    return f"evidence/{company_id}/{digest}.md"


def _snapshot_text(item: EvidenceItem, *, page_text: str | None, captured_at: datetime) -> str:
    header = [
        f"# {item.title}",
        "",
        f"- URL: {item.url}",
        f"- Source: {item.source_name}",
        f"- Published: {item.published_at.isoformat() if item.published_at else 'not given'}",
        f"- Captured: {captured_at.isoformat()}",
        "",
    ]
    if page_text is None:
        body = [
            "The page could not be fetched when this evidence was saved. Quoted at the time:",
            "",
            item.snippet,
        ]
    else:
        body = ["## Page content as fetched", "", page_text]
    return "\n".join([*header, *body]) + "\n"


def _save_snapshot(
    item: EvidenceItem,
    *,
    company_id: str,
    storage: ObjectStorage | None,
    provider: WebIntelProvider | None,
    captured_at: datetime,
) -> str | None:
    """Store a copy of the page. Returns the key, or None if nothing could be stored.

    Never raises: a missing snapshot must not fail the investigation.
    """
    if storage is None:
        return None
    page_text: str | None = None
    if provider is not None:
        try:
            page_text = provider.scrape(item.url).markdown
        except Exception as exc:  # noqa: BLE001 - any fetch failure falls back to the quote
            logger.warning("snapshot: could not fetch %s: %s", item.url, exc)
    key = snapshot_key(company_id, item.url)
    try:
        text = _snapshot_text(item, page_text=page_text, captured_at=captured_at)
        storage.put(key, text.encode("utf-8"), content_type="text/markdown")
    except Exception as exc:  # noqa: BLE001 - storage trouble must not fail the investigation
        logger.warning("snapshot: could not store %s: %s", key, exc)
        return None
    return key


def _recompute(db: Session, company_id: str, *, now: datetime) -> Any:
    from offerkavach.services.status import recompute_company_status

    return recompute_company_status(db, company_id, now=now)


def persist_investigation(
    db: Session,
    *,
    company: Company,
    alert: Alert,
    result: InvestigationResult,
    storage: ObjectStorage | None = None,
    provider: WebIntelProvider | None = None,
    recompute: StatusRecompute | None = None,
    now: datetime | None = None,
) -> list[Evidence]:
    """Write `result` to the database. Does not commit. Returns the evidence rows added.

    - Evidence is unique per company and URL: an item whose URL the company already has is
      skipped (the existing row, its capture time and its alert link are kept).
    - Each new item gets a snapshot under `snapshot_key(...)`; failures leave the key empty.
    - Backup leads for the alert are replaced, so running twice does not duplicate them.
    - `recompute(db, company_id, now=...)` defaults to
      `offerkavach.services.status.recompute_company_status`.
    """
    now = now or datetime.now(UTC)

    known_urls = set(
        db.scalars(select(Evidence.url).where(Evidence.company_id == company.id)).all()
    )
    added: list[Evidence] = []
    for item in result.evidence:
        url = item.url.strip()
        if not url or url in known_urls:
            continue
        known_urls.add(url)
        row = Evidence(
            company_id=company.id,
            alert_id=alert.id,
            signal_type=item.signal_type.value,
            title=item.title,
            url=url,
            source_name=item.source_name,
            snippet=item.snippet,
            published_at=item.published_at,
            supports_risk=item.supports_risk,
            captured_at=now,
        )
        try:
            # A savepoint per item: if another investigation of this company saved the same
            # URL a moment ago, the unique key refuses ours and only this item is skipped.
            with db.begin_nested():
                db.add(row)
                db.flush()
        except IntegrityError:
            taken = db.scalar(
                select(Evidence.id).where(
                    Evidence.company_id == company.id, Evidence.url_key == url_key(url)
                )
            )
            if taken is None:
                raise  # not the duplicate-URL case: a real integrity failure
            logger.info("evidence %s already saved for company %s", url, company.id)
            continue
        # Only the row that won writes the snapshot: the key is the same for every run, so a
        # run that lost must not overwrite the copy the winner's evidence points at.
        row.snapshot_key = _save_snapshot(
            item, company_id=company.id, storage=storage, provider=provider, captured_at=now
        )
        added.append(row)

    db.execute(delete(BackupLead).where(BackupLead.alert_id == alert.id))
    for lead in result.backup_leads:
        db.add(
            BackupLead(
                alert_id=alert.id,
                company_name=lead.company_name[:255],
                role=lead.role[:255] if lead.role else None,
                url=lead.url,
                note=lead.note,
            )
        )

    alert.summary = result.summary
    alert.what_changed = result.what_changed
    alert.counter_arguments = list(result.counter_arguments)
    alert.students_affected = int(
        db.scalar(
            select(func.coalesce(func.sum(Offer.student_count), 0)).where(
                Offer.company_id == company.id
            )
        )
        or 0
    )
    draft = result.email_draft
    if draft is not None:
        alert.email_to = company.hr_email or (draft.to or "").strip() or None
        alert.email_subject = draft.subject
        alert.email_body = draft.body
    else:
        alert.email_to = None
        alert.email_subject = None
        alert.email_body = None

    db.flush()  # the rules read evidence from the database
    status = (recompute or _recompute)(db, company.id, now=now)
    alert.proposed_status = getattr(status, "value", status)
    db.flush()
    return added
