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


def _officer(db, company_id):
    from offerkavach.db.models import Company, Officer

    officer = Officer(
        college_id=db.get(Company, company_id).college_id,
        email="officer@college.example",
        name="Officer",
        password_hash="x",
    )
    db.add(officer)
    db.flush()
    return officer.id


def test_second_job_leaves_an_investigation_that_is_still_running_alone(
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
    assert alert.error is None
    assert len(queue) == 0  # finished quietly; the first job's own message covers a crash


def test_repeated_duplicate_jobs_never_mark_a_running_investigation_failed(
    worker, queue, model, company_id, get_alert, session_factory
):
    _alert_row(
        session_factory,
        company_id,
        state=AlertState.INVESTIGATING.value,
        thread_id="first-thread",
        claimed_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    for _ in range(6):  # more than the worker's attempt limit
        queue.enqueue(investigate_job(company_id))
        worker.run_once()
    alert = get_alert()
    assert (alert.state, alert.thread_id) == (AlertState.INVESTIGATING.value, "first-thread")


def _takeover_during_run(monkeypatch, session_factory, get_alert):
    """Make the first agent step slow enough that another worker takes the alert over."""
    original = handlers.runner.run_investigation

    def slow_run(agent, thread_id, brief):
        result = original(agent, thread_id, brief)
        with session_factory() as db:
            db.execute(
                update(Alert)
                .where(Alert.thread_id == thread_id)
                .values(thread_id="replacement-thread", claimed_at=datetime.now(UTC))
            )
            db.commit()
        return result

    monkeypatch.setattr(handlers.runner, "run_investigation", slow_run)


def test_run_that_lost_its_claim_saves_nothing(
    worker, queue, model, company_id, get_alert, session_factory, monkeypatch
):
    _takeover_during_run(monkeypatch, session_factory, get_alert)
    model.queue(*investigation_script())
    queue.enqueue(investigate_job(company_id))
    worker.run_once()

    alert = get_alert()
    assert (alert.state, alert.thread_id) == (
        AlertState.INVESTIGATING.value,
        "replacement-thread",
    )
    assert alert.summary is None
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Evidence)) == 0


def test_failure_of_a_run_that_lost_its_claim_does_not_fail_the_alert(
    worker, queue, model, company_id, get_alert, session_factory, monkeypatch
):
    def run_then_lose_and_crash(agent, thread_id, brief):
        with session_factory() as db:
            db.execute(
                update(Alert)
                .where(Alert.thread_id == thread_id)
                .values(thread_id="replacement-thread")
            )
            db.commit()
        raise handlers.AgentRunError("the model gave no result")

    monkeypatch.setattr(handlers.runner, "run_investigation", run_then_lose_and_crash)
    queue.enqueue(investigate_job(company_id))
    worker.run_once()

    alert = get_alert()
    assert alert.state == AlertState.INVESTIGATING.value
    assert alert.error is None


def test_check_now_runs_a_failed_investigation_again(
    worker, queue, model, company_id, get_alert, session_factory
):
    _alert_row(session_factory, company_id, state=AlertState.FAILED.value, error="earlier failure")
    # Without the retry flag (a webhook repeat, a late redelivery) a failed alert stays failed.
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    assert get_alert().state == AlertState.FAILED.value

    model.queue(*investigation_script())
    job = investigate_job(company_id)
    job.payload["retry_failed"] = True
    queue.enqueue(job)
    worker.run_once()
    alert = get_alert()
    assert (alert.state, alert.error) == (AlertState.AWAITING_REVIEW.value, None)


def test_failed_alert_that_reached_a_send_attempt_is_not_run_again(
    worker, queue, model, company_id, get_alert, session_factory
):
    _alert_row(
        session_factory,
        company_id,
        state=AlertState.FAILED.value,
        email_message_id="pending:2027-01-01T00:00:00+00:00",
    )
    job = investigate_job(company_id)
    job.payload["retry_failed"] = True
    queue.enqueue(job)
    worker.run_once()
    assert get_alert().state == AlertState.FAILED.value
    assert model.requests == []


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


def test_address_proposed_by_the_model_at_the_pause_is_checked_before_it_is_shown(
    worker, queue, model, company_id, get_alert, session_factory
):
    with session_factory() as db:
        from offerkavach.db.models import Company

        db.get(Company, company_id).hr_email = None
        db.commit()
    model.queue(*investigation_script(propose_to="hr@acme.example, boss@acme.example"))
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    alert = get_alert()
    assert alert.state == AlertState.AWAITING_REVIEW.value
    assert alert.email_to is None


def test_edit_with_a_malformed_recipient_sends_nothing_and_reopens_the_alert(
    worker, queue, model, company_id, get_alert, sender
):
    model.queue(*investigation_script())
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    alert = get_alert()

    queue.enqueue(resume_job(alert.id, "edit", email_to="hr@acme.example; x@evil.example"))
    worker.run_once()
    alert = get_alert()
    assert sender.sent == []
    assert alert.state == AlertState.AWAITING_REVIEW.value
    assert "single valid email address" in alert.error


def test_job_that_is_not_the_recorded_decision_is_ignored(
    worker, queue, model, company_id, get_alert, sender, session_factory
):
    model.queue(*investigation_script())
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    alert = get_alert()
    with session_factory() as db:
        officer_id = _officer(db, company_id)
        db.execute(
            update(Alert)
            .where(Alert.id == alert.id)
            .values(decision="reject", decided_by=officer_id)
        )
        db.commit()

    queue.enqueue(resume_job(alert.id, "approve"))  # left over from an earlier decision
    worker.run_once()
    assert sender.sent == []
    assert get_alert().state == AlertState.AWAITING_REVIEW.value

    model.queue(ai(content="Understood. The email was not sent."))
    queue.enqueue(resume_job(alert.id, "reject", key="res-2"))
    worker.run_once()
    assert get_alert().state == AlertState.REJECTED.value


def test_dismissal_after_a_reopened_approval_still_closes_the_paused_run(
    worker, queue, model, company_id, get_alert, sender, session_factory
):
    """An approval that could not be carried out reopens the alert. A dismissal that follows
    sends a reject job, which must not be mistaken for a leftover of the approval."""
    model.queue(*investigation_script())
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    alert = get_alert()
    with session_factory() as db:
        officer_id = _officer(db, company_id)
        db.execute(
            update(Alert).where(Alert.id == alert.id).values(decision="edit", decided_by=officer_id)
        )
        db.commit()
    queue.enqueue(resume_job(alert.id, "edit", email_to="not an address"))
    worker.run_once()
    reopened = get_alert()
    assert (reopened.decided_by, reopened.decision) == (None, None)

    # What the dismiss route records, then the closing job it queues.
    with session_factory() as db:
        db.execute(
            update(Alert)
            .where(Alert.id == alert.id)
            .values(state=AlertState.DISMISSED.value, decision="reject", decided_by=officer_id)
        )
        db.commit()
    model.queue(ai(content="Understood. The email was not sent."))
    queue.enqueue(resume_job(alert.id, "reject", key="res-2"))
    worker.run_once()
    assert handlers.runner.get_pending_email(worker.deps.agent, alert.thread_id) is None
    assert get_alert().state == AlertState.DISMISSED.value
    assert sender.sent == []


def test_closing_job_for_a_dismissed_alert_runs_whatever_decision_is_on_record(
    worker, queue, model, company_id, get_alert, session_factory
):
    model.queue(*investigation_script())
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    alert = get_alert()
    with session_factory() as db:
        db.execute(
            update(Alert)
            .where(Alert.id == alert.id)
            .values(state=AlertState.DISMISSED.value, decision="approve")
        )
        db.commit()
    model.queue(ai(content="Understood. The email was not sent."))
    queue.enqueue(resume_job(alert.id, "reject"))
    worker.run_once()
    assert handlers.runner.get_pending_email(worker.deps.agent, alert.thread_id) is None


def test_second_copy_of_a_retry_does_not_run_the_check_a_third_time(
    worker, queue, model, company_id, get_alert, session_factory
):
    _alert_row(
        session_factory,
        company_id,
        state=AlertState.FAILED.value,
        thread_id="failed-thread",
        error="earlier failure",
    )

    def retry_job():
        job = investigate_job(company_id)
        job.payload |= {"retry_failed": True, "retry_thread": "failed-thread"}
        return job

    # The retry itself fails for good.
    queue.enqueue(retry_job())
    worker.run_once()
    failed_again = get_alert()
    assert failed_again.state == AlertState.FAILED.value
    assert failed_again.thread_id != "failed-thread"
    calls = len(model.requests)

    # The copy queued by a second click names the first failure, which is no longer current.
    queue.enqueue(retry_job())
    worker.run_once()
    assert len(model.requests) == calls
    assert get_alert().thread_id == failed_again.thread_id


def test_failure_is_not_recorded_against_an_alert_another_run_has_claimed(
    worker, company_id, get_alert, session_factory
):
    _alert_row(
        session_factory,
        company_id,
        state=AlertState.INVESTIGATING.value,
        thread_id="replacement-thread",
        claimed_at=datetime.now(UTC),
    )
    handlers.mark_alert_failed(investigate_job(company_id), "old run failed", worker.deps)
    alert = get_alert()
    assert (alert.state, alert.error) == (AlertState.INVESTIGATING.value, None)

    with session_factory() as db:
        db.execute(update(Alert).values(claimed_at=None))
        db.commit()
    handlers.mark_alert_failed(investigate_job(company_id), "no run left", worker.deps)
    assert get_alert().state == AlertState.FAILED.value


def test_late_copy_of_a_failed_decision_cannot_reopen_the_decision_that_replaced_it(
    worker, queue, model, company_id, get_alert, session_factory, monkeypatch
):
    """Two deliveries of one decision overlap. The first reopens the alert and the officer
    decides again; when the second then fails too, the new decision must stay on record."""
    model.queue(*investigation_script())
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    alert = get_alert()
    with session_factory() as db:
        officer_id = _officer(db, company_id)
        db.execute(
            update(Alert)
            .where(Alert.id == alert.id)
            .values(decision="edit", decided_by=officer_id, decision_token="first")
        )
        db.commit()

    original = handlers._approve

    def approve_while_the_officer_decides_again(db, alert_row, payload, deps):
        # The other delivery has reopened the alert and a new decision is now recorded.
        with session_factory() as other:
            other.execute(
                update(Alert)
                .where(Alert.id == alert.id)
                .values(decision="edit", decided_by=officer_id, decision_token="second")
            )
            other.commit()
        return original(db, alert_row, payload, deps)

    monkeypatch.setattr(handlers, "_approve", approve_while_the_officer_decides_again)
    queue.enqueue(resume_job(alert.id, "edit", email_to="not an address", decision_token="first"))
    worker.run_once()

    after = get_alert()
    assert (after.decided_by, after.decision, after.decision_token) == (
        officer_id,
        "edit",
        "second",
    )


def test_job_for_an_earlier_decision_of_the_same_kind_is_ignored(
    worker, queue, model, company_id, get_alert, sender, session_factory
):
    model.queue(*investigation_script())
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    alert = get_alert()
    with session_factory() as db:
        officer_id = _officer(db, company_id)
        db.execute(
            update(Alert)
            .where(Alert.id == alert.id)
            .values(decision="edit", decided_by=officer_id, decision_token="second")
        )
        db.commit()
    queue.enqueue(resume_job(alert.id, "edit", email_body="old text", decision_token="first"))
    worker.run_once()
    assert sender.sent == []
    assert get_alert().state == AlertState.AWAITING_REVIEW.value
