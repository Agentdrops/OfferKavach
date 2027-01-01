"""Alerts and the officer's decisions on them.

Nothing is sent from here. A decision becomes a `resume` job; the worker resumes the paused
agent run, sends the email on approve or edit, and moves the alert to its next state.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from offerkavach.api.schemas import AlertDetail, AlertSummary, DecisionRequest, DismissRequest
from offerkavach.auth.deps import CurrentOfficer, DbSession, Queue, Storage
from offerkavach.contracts.domain import AlertState, Decision, Job, JobType
from offerkavach.db.models import Alert
from offerkavach.services import views

router = APIRouter()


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
    if alert.decided_by is not None:
        # The state only moves once the worker has acted, so a second click must not enqueue
        # another decision that could carry different email text.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A decision on this alert is already being processed.",
        )


def _resume_job(alert: Alert, decision: Decision, *, with_email: bool) -> Job:
    return Job(
        type=JobType.RESUME,
        idempotency_key=f"resume:{alert.id}",
        payload={
            "alert_id": alert.id,
            "decision": decision.value,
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
        missing = [
            name
            for name, value in (
                ("email_to", email_to),
                ("email_subject", subject),
                ("email_body", text),
            )
            if not (value and value.strip())
        ]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Cannot send without {', '.join(missing)}.",
            )
        alert.email_to, alert.email_subject, alert.email_body = email_to, subject, text

    alert.decided_by = officer.id
    job = _resume_job(alert, body.decision, with_email=sends_email)
    db.commit()
    queue.enqueue(job)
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
    _require_awaiting_review(alert)
    alert.state = AlertState.DISMISSED.value
    alert.decision_note = body.note if body else None
    alert.decided_by = officer.id
    # Close the paused agent run; a reject sends nothing.
    job = _resume_job(alert, Decision.REJECT, with_email=False)
    db.commit()
    queue.enqueue(job)
    return views.alert_detail(alert, storage)
