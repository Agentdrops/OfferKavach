"""Races and refusals: duplicate deliveries, model-supplied recipients, emails that cannot be
put up for approval."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from worker_support import investigate_job, investigation_script, resume_job

from offerkavach.agent.testing import ai
from offerkavach.contracts.domain import AlertState
from offerkavach.db.models import Alert, Evidence
from offerkavach.worker import handlers


def _alert_row(session_factory, company_id, **values):
    with session_factory() as db:
        from offerkavach.db.models import Company

        company = db.get(Company, company_id)
        alert = Alert(
            college_id=company.college_id,
            company_id=company.id,
            idempotency_key="inv-1",
            **values,
        )
        db.add(alert)
        db.commit()
        return alert.id


def test_second_delivery_waits_while_the_first_is_still_investigating(
    worker, queue, model, company_id, get_alert, session_factory
):
    # The first delivery claimed the investigation a minute ago and is still running.
    _alert_row(
        session_factory,
        company_id,
        state=AlertState.INVESTIGATING.value,
        thread_id="first-thread",
        claimed_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    queue.enqueue(investigate_job(company_id))
    worker.run_once()

    alert = get_alert()
    assert model.requests == []  # the agent did not start a second time
    assert (alert.state, alert.thread_id) == (AlertState.INVESTIGATING.value, "first-thread")
    assert len(queue) == 1  # handed back to be looked at again later


def test_a_claim_left_by_a_dead_worker_lapses(
    worker, queue, model, company_id, get_alert, session_factory
):
    _alert_row(
        session_factory,
        company_id,
        state=AlertState.INVESTIGATING.value,
        thread_id="dead-thread",
        claimed_at=datetime.now(UTC) - timedelta(hours=1),
    )
    model.queue(*investigation_script())
    queue.enqueue(investigate_job(company_id))
    worker.run_once()

    alert = get_alert()
    assert alert.state == AlertState.AWAITING_REVIEW.value
    assert alert.thread_id != "dead-thread"


def test_model_cannot_replace_the_hr_address_on_file(
    worker, queue, model, company_id, get_alert, sender
):
    model.queue(*investigation_script(propose_to="someone@elsewhere.example"))
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    alert = get_alert()
    assert alert.email_to == "hr@acme.example"

    queue.enqueue(resume_job(alert.id, "approve"))
    worker.run_once()
    [email] = sender.sent
    assert email.to == "hr@acme.example"


def test_email_that_cannot_be_put_up_for_approval_fails_the_alert_but_keeps_the_evidence(
    worker, queue, model, company_id, get_alert, session_factory
):
    script = investigation_script()[:-1]  # everything except the proposal
    # Asked twice to propose the email, the model only talks.
    model.queue(*script, ai(content="I will not call the tool."), ai(content="Still no."))
    queue.enqueue(investigate_job(company_id))
    worker.run_once()

    alert = get_alert()
    assert alert.state == AlertState.FAILED.value
    assert "could not be put up for approval" in alert.error
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Evidence)) == 2


def test_proposal_is_asked_for_a_second_time_before_giving_up(
    worker, queue, model, company_id, get_alert
):
    script = investigation_script()
    model.queue(*script[:-1], ai(content="One moment."), script[-1])
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    assert get_alert().state == AlertState.AWAITING_REVIEW.value


def test_send_claim_is_refused_once_the_alert_has_left_review(
    session_factory, company_id, get_alert
):
    alert_id = _alert_row(session_factory, company_id, state=AlertState.DISMISSED.value)
    with session_factory() as db:
        alert = db.get(Alert, alert_id)
        assert handlers._claim_send(db, alert, datetime.now(UTC)) is False
    assert get_alert().email_message_id is None

    with session_factory() as db:
        db.execute(
            update(Alert).where(Alert.id == alert_id).values(state=AlertState.AWAITING_REVIEW.value)
        )
        db.commit()
        assert handlers._claim_send(db, db.get(Alert, alert_id), datetime.now(UTC)) is True
