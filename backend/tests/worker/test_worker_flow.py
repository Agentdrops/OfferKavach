"""Investigate, pause, decide, send: the whole path through the worker with a scripted model."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from worker_support import (
    BODY,
    NEWS_URL,
    SUBJECT,
    closing_turn,
    investigate_job,
    investigation_script,
    resume_job,
)

from offerkavach.agent import runner
from offerkavach.agent.runner import EmailFields
from offerkavach.contracts.domain import AlertState
from offerkavach.contracts.ports import ProviderError
from offerkavach.db.models import Alert, BackupLead, Company, Evidence
from offerkavach.email.errors import EmailSendError
from offerkavach.worker.handlers import CLAIM_PREFIX


def _run(worker, queue, job):
    queue.enqueue(job)
    assert worker.run_once() == 1


def _investigated(worker, queue, model, company_id, get_alert, **script):
    model.queue(*investigation_script(**script))
    _run(worker, queue, investigate_job(company_id))
    alert = get_alert()
    assert alert.state == AlertState.AWAITING_REVIEW.value, alert.error
    return alert


def _set(session_factory, alert_id, **values):
    with session_factory() as db:
        db.execute(update(Alert).where(Alert.id == alert_id).values(**values))
        db.commit()


def test_investigate_pauses_for_review_and_sends_nothing(
    worker, queue, model, company_id, get_alert, sender, storage, status, session_factory, deps
):
    alert = _investigated(worker, queue, model, company_id, get_alert)

    assert alert.thread_id
    assert alert.summary and alert.what_changed
    assert alert.counter_arguments and "offers-stand" in alert.counter_arguments[0]
    assert alert.students_affected == 17
    assert alert.proposed_status == "ask_hr"
    assert status.calls == [company_id]
    assert (alert.email_to, alert.email_subject, alert.email_body) == (
        "hr@acme.example",
        SUBJECT,
        BODY,
    )
    assert alert.email_message_id is None
    assert sender.sent == []
    assert model.remaining == 0
    assert len(queue) == 0  # acknowledged

    with session_factory() as db:
        evidence = db.scalars(select(Evidence).where(Evidence.alert_id == alert.id)).all()
        assert {e.url for e in evidence} == {NEWS_URL, "https://acme.example/press/offers-stand"}
        assert all(e.snapshot_key in storage.objects for e in evidence)
        assert db.scalar(select(func.count()).select_from(BackupLead)) == 1

    # The agent thread is paused on exactly the email the alert shows.
    assert runner.get_pending_email(deps.agent, alert.thread_id) == EmailFields(
        "hr@acme.example", SUBJECT, BODY
    )


def test_approve_sends_exactly_one_email(worker, queue, model, company_id, get_alert, sender):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    _run(worker, queue, resume_job(alert.id, "approve"))

    [email] = sender.sent
    assert (email.to, email.subject, email.body) == ("hr@acme.example", SUBJECT, BODY)
    alert = get_alert()
    assert alert.state == AlertState.EMAIL_SENT.value
    assert alert.email_message_id == "msg-1"
    assert alert.error is None
    assert len(queue) == 0


def test_resume_delivered_twice_sends_once(worker, queue, model, company_id, get_alert, sender):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    _run(worker, queue, resume_job(alert.id, "approve"))
    _run(worker, queue, resume_job(alert.id, "approve"))
    _run(worker, queue, resume_job(alert.id, "edit", key="res-2", email_subject="Changed"))

    assert len(sender.sent) == 1
    alert = get_alert()
    assert alert.state == AlertState.EMAIL_SENT.value
    assert alert.email_message_id == "msg-1"
    assert alert.email_subject == SUBJECT


def test_investigate_delivered_twice_runs_the_agent_once(
    worker, queue, model, company_id, get_alert, session_factory
):
    first = _investigated(worker, queue, model, company_id, get_alert)
    calls = len(model.requests)
    # The script is used up: a second agent run would raise ScriptExhaustedError.
    _run(worker, queue, investigate_job(company_id))

    assert len(model.requests) == calls
    again = get_alert()
    assert (again.id, again.thread_id, again.state) == (first.id, first.thread_id, first.state)
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Alert)) == 1
        assert db.scalar(select(func.count()).select_from(Evidence)) == 2
    assert len(queue) == 0


def test_edit_sends_the_officers_version(worker, queue, model, company_id, get_alert, sender):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    _run(
        worker,
        queue,
        resume_job(
            alert.id,
            "edit",
            email_to="campus@acme.example",
            email_subject="Joining dates for July",
            email_body="Edited by the officer.",
        ),
    )

    [email] = sender.sent
    assert (email.to, email.subject, email.body) == (
        "campus@acme.example",
        "Joining dates for July",
        "Edited by the officer.",
    )
    alert = get_alert()
    assert alert.state == AlertState.EMAIL_SENT.value
    assert (alert.email_to, alert.email_subject, alert.email_body) == (
        "campus@acme.example",
        "Joining dates for July",
        "Edited by the officer.",
    )


def test_partial_edit_keeps_the_other_fields(worker, queue, model, company_id, get_alert, sender):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    _run(worker, queue, resume_job(alert.id, "edit", email_subject="Only the subject changed"))
    [email] = sender.sent
    assert (email.to, email.subject, email.body) == (
        "hr@acme.example",
        "Only the subject changed",
        BODY,
    )


def test_reject_ends_the_run_and_sends_nothing(
    worker, queue, model, company_id, get_alert, sender, deps
):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    model.queue(closing_turn())
    _run(worker, queue, resume_job(alert.id, "reject"))

    assert sender.sent == []
    alert = get_alert()
    assert alert.state == AlertState.REJECTED.value
    assert runner.get_pending_email(deps.agent, alert.thread_id) is None
    assert runner.get_approved_email(deps.agent, alert.thread_id) is None

    # Delivered again: nothing pending, nothing changes, the model is not called.
    _run(worker, queue, resume_job(alert.id, "reject"))
    assert get_alert().state == AlertState.REJECTED.value
    # An approval that arrives after a rejection sends nothing.
    _run(worker, queue, resume_job(alert.id, "approve", key="res-late"))
    assert sender.sent == []
    assert get_alert().state == AlertState.REJECTED.value


def test_reject_leaves_a_dismissed_alert_dismissed(
    worker, queue, model, company_id, get_alert, sender, session_factory, deps
):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    _set(session_factory, alert.id, state=AlertState.DISMISSED.value)
    model.queue(closing_turn())
    _run(worker, queue, resume_job(alert.id, "reject"))

    assert get_alert().state == AlertState.DISMISSED.value
    assert runner.get_pending_email(deps.agent, alert.thread_id) is None  # the run ended
    assert sender.sent == []


def test_approve_on_a_dismissed_alert_sends_nothing(
    worker, queue, model, company_id, get_alert, sender, session_factory
):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    _set(session_factory, alert.id, state=AlertState.DISMISSED.value)
    _run(worker, queue, resume_job(alert.id, "approve"))
    assert sender.sent == []
    assert get_alert().state == AlertState.DISMISSED.value


def test_model_changed_recipient_is_what_the_officer_sees_and_approves(
    worker, queue, model, company_id, get_alert, sender
):
    # The draft had no recipient, so the alert falls back to the HR address on file. The
    # model proposes with an empty recipient; approving must still send to the shown one.
    alert = _investigated(worker, queue, model, company_id, get_alert, propose_to="")
    assert alert.email_to == "hr@acme.example"
    _run(worker, queue, resume_job(alert.id, "approve"))
    [email] = sender.sent
    assert email.to == "hr@acme.example"


def test_no_recipient_keeps_the_alert_in_review_until_one_is_added(
    worker, queue, model, company_id, get_alert, sender, session_factory
):
    with session_factory() as db:
        db.execute(update(Company).where(Company.id == company_id).values(hr_email=None))
        db.commit()
    alert = _investigated(worker, queue, model, company_id, get_alert, propose_to="")
    assert alert.email_to is None
    with session_factory() as db:  # as the API does when the officer decides
        db.execute(update(Alert).where(Alert.id == alert.id).values(decided_by="officer-1"))
        db.commit()

    _run(worker, queue, resume_job(alert.id, "approve"))
    alert = get_alert()
    assert sender.sent == []
    assert alert.state == AlertState.AWAITING_REVIEW.value
    assert "recipient" in alert.error
    assert alert.decided_by is None  # reopened, so the API accepts a corrected decision

    _run(worker, queue, resume_job(alert.id, "edit", key="res-2", email_to="hr@acme.example"))
    [email] = sender.sent
    assert email.to == "hr@acme.example"
    alert = get_alert()
    assert alert.state == AlertState.EMAIL_SENT.value
    assert alert.error is None


def test_investigation_without_a_draft_has_nothing_to_approve(
    worker, queue, model, company_id, get_alert, sender, deps
):
    alert = _investigated(worker, queue, model, company_id, get_alert, email=False)
    assert alert.email_subject is None
    assert runner.get_pending_email(deps.agent, alert.thread_id) is None

    _run(worker, queue, resume_job(alert.id, "approve"))
    alert = get_alert()
    assert sender.sent == []
    assert alert.state == AlertState.AWAITING_REVIEW.value
    assert "no email waiting" in alert.error

    _run(worker, queue, resume_job(alert.id, "reject", key="res-2"))
    assert get_alert().state == AlertState.REJECTED.value


def test_provider_tool_error_does_not_fail_the_investigation(
    worker, queue, model, company_id, get_alert, provider
):
    provider.fail["search_news"] = ProviderError("upstream 503", retryable=True)
    alert = _investigated(worker, queue, model, company_id, get_alert)
    assert alert.state == AlertState.AWAITING_REVIEW.value
    assert ("search_news", "Acme onboarding delay") in provider.calls


def test_refused_send_is_retried_and_still_sends_once(
    worker, queue, model, company_id, get_alert, sender
):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    sender.failures.append(EmailSendError("throttled", retryable=True))
    queue.enqueue(resume_job(alert.id, "approve"))

    worker.run_once()
    assert sender.sent == []
    alert = get_alert()
    assert alert.state == AlertState.AWAITING_REVIEW.value
    assert alert.email_message_id is None  # the claim was released
    assert len(queue) == 1  # nacked

    worker.run_once()
    assert len(sender.sent) == 1
    assert get_alert().state == AlertState.EMAIL_SENT.value
    assert len(queue) == 0


def test_rejected_address_fails_the_alert(worker, queue, model, company_id, get_alert, sender):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    sender.failures.append(EmailSendError("address rejected", retryable=False))
    _run(worker, queue, resume_job(alert.id, "approve"))
    alert = get_alert()
    assert alert.state == AlertState.FAILED.value
    assert "address rejected" in alert.error
    assert sender.sent == []
    assert len(queue) == 0


def test_unknown_send_outcome_is_never_sent_again(
    worker, queue, model, company_id, get_alert, sender
):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    sender.failures.append(RuntimeError("connection reset after request was written"))
    _run(worker, queue, resume_job(alert.id, "approve"))

    alert = get_alert()
    assert alert.state == AlertState.FAILED.value
    assert "outcome unknown" in alert.error
    assert alert.email_message_id.startswith(CLAIM_PREFIX)

    _run(worker, queue, resume_job(alert.id, "approve"))
    assert sender.sent == []


def test_send_in_progress_elsewhere_is_left_alone(
    worker, queue, model, company_id, get_alert, sender, session_factory
):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    fresh = f"{CLAIM_PREFIX}{datetime.now(UTC).isoformat()}"
    _set(session_factory, alert.id, email_message_id=fresh)

    queue.enqueue(resume_job(alert.id, "approve"))
    worker.run_once()
    assert sender.sent == []
    assert get_alert().state == AlertState.AWAITING_REVIEW.value
    assert len(queue) == 1  # nacked: look again later

    # The other delivery finishes. The redelivery now sees a real message id and stops.
    _set(
        session_factory,
        alert.id,
        email_message_id="msg-from-other-worker",
        state=AlertState.EMAIL_SENT.value,
    )
    worker.run_once()
    assert sender.sent == []
    assert get_alert().email_message_id == "msg-from-other-worker"
    assert len(queue) == 0


def test_abandoned_claim_is_reported_not_resent(
    worker, queue, model, company_id, get_alert, sender, session_factory
):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    old = f"{CLAIM_PREFIX}{(datetime.now(UTC) - timedelta(hours=1)).isoformat()}"
    _set(session_factory, alert.id, email_message_id=old)
    _run(worker, queue, resume_job(alert.id, "approve"))
    alert = get_alert()
    assert sender.sent == []
    assert alert.state == AlertState.FAILED.value
    assert "may or may not have been sent" in alert.error


def test_crash_after_resume_before_send_is_finished_by_redelivery(
    worker, queue, model, company_id, get_alert, sender, deps
):
    alert = _investigated(worker, queue, model, company_id, get_alert)
    # First delivery got as far as resuming the graph, then the process died.
    approved = EmailFields("hr@acme.example", SUBJECT, BODY)
    assert runner.decide_email(deps.agent, alert.thread_id, approved=approved)

    _run(worker, queue, resume_job(alert.id, "approve"))
    [email] = sender.sent
    assert email.to == "hr@acme.example"
    assert get_alert().state == AlertState.EMAIL_SENT.value


def test_interrupted_investigation_is_rerun_on_a_new_thread(
    worker, queue, model, company_id, get_alert
):
    # First delivery: the model call fails in a retryable way part-way through.
    queue.enqueue(investigate_job(company_id))
    model.queue()  # empty script

    class Overloaded(Exception):
        status_code = 529

    original = type(model)._generate

    def flaky(self, *args, **kwargs):
        raise Overloaded("overloaded")

    type(model)._generate = flaky
    try:
        worker.run_once()
    finally:
        type(model)._generate = original
    first = get_alert()
    assert first.state == AlertState.INVESTIGATING.value
    assert len(queue) == 1

    model.queue(*investigation_script())
    worker.run_once()
    second = get_alert()
    assert second.id == first.id
    assert second.thread_id != first.thread_id
    assert second.state == AlertState.AWAITING_REVIEW.value


@pytest.mark.parametrize("decision", ["approve", "edit", "reject"])
def test_resume_for_unknown_alert_is_dropped(worker, queue, sender, decision):
    _run(worker, queue, resume_job("missing", decision))
    assert sender.sent == []
    assert len(queue) == 0
