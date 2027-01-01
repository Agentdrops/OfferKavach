"""Alerts and the officer's decisions on them.

Nothing is sent from here. A decision becomes a `resume` job; the worker resumes the paused
agent run, sends the email on approve or edit, and moves the alert to its next state.

A recorded decision is never taken back here. When the queue does not confirm the job, it may
still have accepted it, so the decision stays and the request answers 503; repeating the same
decision queues the same job again (the worker acts on it once), and a different decision is
refused. The same holds for a dismissal: dismissing a dismissed alert queues its closing job
again.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import update

from offerkavach.api.schemas import AlertDetail, AlertSummary, DecisionRequest, DismissRequest
from offerkavach.auth.deps import CurrentOfficer, DbSession, Queue, Storage
from offerkavach.contracts.domain import AlertState, Decision, Job, JobType
from offerkavach.db.models import Alert
from offerkavach.services import views

router = APIRouter()
logger = logging.getLogger(__name__)

_ALREADY_DECIDED = "A decision on this alert is already being processed."
_DIFFERENT_DECISION = (
    "A different decision on this alert has already been recorded and may be under way. "
    "Reload the page to see it."
)


def _alert_or_404(db: DbSession, college_id: str, alert_id: str) -> Alert:
    alert = views.get_alert(db, college_id, alert_id)
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    return alert


def _require_awaiting_review(alert: Alert) -> None:
    if alert.state != AlertState.AWAITING_REVIEW.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This alert is {alert.state.replace('_', ' ')} and can no longer be changed.",
        )


def _require_undecided(alert: Alert) -> None:
    if alert.decided_by is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_ALREADY_DECIDED)


def _recorded_decision(alert: Alert) -> Decision | None:
    try:
        return Decision(alert.decision) if alert.decision else None
    except ValueError:
        return None


def _repeats(
    alert: Alert, recorded: Decision, sends_email: bool, fields: dict[str, str | None]
) -> bool:
    """Whether a request asks for the decision already on record.

    Approve and edit both mean "send exactly this email", so either repeats the other when the
    email comes out the same as the one saved with the first decision.
    """
    if recorded is Decision.REJECT:
        return not sends_email
    return sends_email and fields == {
        "email_to": alert.email_to,
        "email_subject": alert.email_subject,
        "email_body": alert.email_body,
    }


def _enqueue_or_503(queue: Queue, job: Job, alert: Alert, detail: str) -> None:
    """Queue the job, or answer 503 and leave what was recorded in place.

    An error from the queue does not mean the job was refused: the queue may have accepted it
    before the reply was lost. Undoing the decision would then let a second, different decision
    be queued behind the first and the worker act on the wrong one. So the record stays, and
    the officer repeats the same request, which queues the same job again.
    """
    try:
        queue.enqueue(job)
    except Exception:
        logger.exception("alert %s: %s job could not be queued", alert.id, job.idempotency_key)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail
        ) from None


def _claim(db: DbSession, alert: Alert, officer_id: str, **values: object) -> None:
    """Record the decision only if nobody else has. One UPDATE, so two requests arriving
    together cannot both win and queue conflicting jobs."""
    claimed = db.execute(
        update(Alert)
        .where(
            Alert.id == alert.id,
            Alert.state == AlertState.AWAITING_REVIEW.value,
            Alert.decided_by.is_(None),
        )
        # A fresh token for each recorded decision; the job carries it to the worker.
        .values(decided_by=officer_id, decision_token=uuid.uuid4().hex, **values)
    ).rowcount
    if claimed != 1:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_ALREADY_DECIDED)
    db.commit()
    db.refresh(alert)


def _resume_job(alert: Alert, decision: Decision, *, with_email: bool) -> Job:
    return Job(
        type=JobType.RESUME,
        idempotency_key=f"resume:{alert.id}",
        payload={
            "alert_id": alert.id,
            "decision": decision.value,
            "decision_token": alert.decision_token,
            "email_to": alert.email_to if with_email else None,
            "email_subject": alert.email_subject if with_email else None,
            "email_body": alert.email_body if with_email else None,
        },
    )


@router.get("")
def list_alerts(
    officer: CurrentOfficer, db: DbSession, state: AlertState | None = None
) -> list[AlertSummary]:
    return views.list_alerts(db, officer.college_id, state)


@router.get("/{alert_id}")
def get_alert(
    alert_id: str, officer: CurrentOfficer, db: DbSession, storage: Storage
) -> AlertDetail:
    return views.alert_detail(_alert_or_404(db, officer.college_id, alert_id), storage)


@router.post("/{alert_id}/decision")
def decide(
    alert_id: str,
    body: DecisionRequest,
    officer: CurrentOfficer,
    db: DbSession,
    queue: Queue,
    storage: Storage,
) -> AlertDetail:
    alert = _alert_or_404(db, officer.college_id, alert_id)
    _require_awaiting_review(alert)

    fields: dict[str, str | None] = {}
    sends_email = body.decision in (Decision.APPROVE, Decision.EDIT)
    if sends_email:
        # Work out what would be sent before touching the row, so a 422 saves nothing.
        email_to, subject, text = alert.email_to, alert.email_subject, alert.email_body
        if body.decision is Decision.EDIT:
            email_to = body.email_to or email_to
            subject = body.email_subject if body.email_subject is not None else subject
            text = body.email_body if body.email_body is not None else text
        else:
            # Approve sends the draft as it stands; the body may only fill in a missing address.
            email_to = email_to or body.email_to
        fields = {"email_to": email_to, "email_subject": subject, "email_body": text}
        missing = [name for name, value in fields.items() if not (value and value.strip())]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Cannot send without {', '.join(missing)}.",
            )

    if alert.decided_by is None:
        decision = body.decision
        _claim(db, alert, officer.id, decision=decision.value, **fields)
    else:
        # A decision is on record and its job may already be with the worker. A second,
        # different job could be acted on in either order, so this request may only repeat
        # the recorded decision: the same job is queued again and the worker acts on it once.
        recorded = _recorded_decision(alert)
        if recorded is None or not _repeats(alert, recorded, sends_email, fields):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_DIFFERENT_DECISION)
        decision = recorded

    _enqueue_or_503(
        queue,
        _resume_job(alert, decision, with_email=decision is not Decision.REJECT),
        alert,
        "Your decision is saved, but it could not be confirmed that it was started. "
        "Make the same decision again to be sure it goes through.",
    )
    return views.alert_detail(alert, storage)


@router.post("/{alert_id}/dismiss")
def dismiss(
    alert_id: str,
    officer: CurrentOfficer,
    db: DbSession,
    queue: Queue,
    storage: Storage,
    body: DismissRequest | None = None,
) -> AlertDetail:
    alert = _alert_or_404(db, officer.college_id, alert_id)
    # Dismissing a dismissed alert changes nothing on it and only queues the closing job
    # again, which is how a dismissal whose job was not queued gets finished.
    if alert.state != AlertState.DISMISSED.value:
        _require_awaiting_review(alert)
        _require_undecided(alert)
        _claim(
            db,
            alert,
            officer.id,
            state=AlertState.DISMISSED.value,
            # The closing job is a reject, and the worker acts only on the recorded decision.
            decision=Decision.REJECT.value,
            decision_note=body.note if body else None,
        )
    # Close the paused agent run; a reject sends nothing, and for a dismissed alert the worker
    # leaves the state alone. Closing a run that is already closed does nothing.
    _enqueue_or_503(
        queue,
        _resume_job(alert, Decision.REJECT, with_email=False),
        alert,
        "The alert is dismissed and nothing will be sent, but its investigation could not be "
        "closed just now. Dismiss it again in a minute to finish.",
    )
    return views.alert_detail(alert, storage)
