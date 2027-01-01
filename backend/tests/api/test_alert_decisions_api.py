from __future__ import annotations

import pytest
from sqlalchemy import update

from offerkavach.api import alerts as alerts_api
from offerkavach.contracts.domain import JobType
from offerkavach.db.models import Alert
from offerkavach.queue.factory import get_queue
from tests.api.seeding import add_alert, add_company
from tests.conftest import API


@pytest.fixture
def company(db, tenant):
    return add_company(db, tenant)


def decide(client, tenant, alert, **body):
    return client.post(f"{API}/alerts/{alert.id}/decision", json=body, headers=tenant.headers)


def only_job(queue):
    [received] = queue.receive(max_jobs=5)
    return received.job


def test_approve_enqueues_resume_and_leaves_state_alone(client, tenant, db, company, queue):
    alert = add_alert(db, company)
    res = decide(client, tenant, alert, decision="approve")
    assert res.status_code == 200
    assert res.json()["state"] == "awaiting_review"
    assert res.json()["email_to"] == "hr@acme.test"

    job = only_job(queue)
    assert job.type == JobType.RESUME
    assert job.idempotency_key == f"resume:{alert.id}"
    assert job.payload == {
        "alert_id": alert.id,
        "decision": "approve",
        "email_to": "hr@acme.test",
        "email_subject": "Confirming joining dates",
        "email_body": "Could you confirm the joining date for our students?",
    }
    db.refresh(alert)
    assert alert.state == "awaiting_review"
    assert alert.decided_by == tenant.officer.id
    assert alert.email_message_id is None


def test_approve_ignores_edits_but_fills_a_missing_address(client, tenant, db, company, queue):
    alert = add_alert(db, company, email_to=None)
    res = decide(
        client,
        tenant,
        alert,
        decision="approve",
        email_to=" hr@acme.test ",
        email_subject="Changed subject",
    )
    assert res.status_code == 200
    payload = only_job(queue).payload
    assert payload["email_to"] == "hr@acme.test"
    assert payload["email_subject"] == "Confirming joining dates"
    db.refresh(alert)
    assert alert.email_to == "hr@acme.test"
    assert alert.email_subject == "Confirming joining dates"


@pytest.mark.parametrize("decision", ["approve", "edit"])
def test_sending_without_an_address_is_422(client, tenant, db, company, queue, decision):
    alert = add_alert(db, company, email_to=None)
    res = decide(client, tenant, alert, decision=decision, email_subject="New subject")
    assert res.status_code == 422
    assert "email_to" in res.json()["detail"]
    assert len(queue) == 0
    db.refresh(alert)
    assert alert.decided_by is None
    assert alert.email_subject == "Confirming joining dates"


def test_sending_without_a_draft_is_422(client, tenant, db, company, queue):
    alert = add_alert(db, company, email_subject=None, email_body=None)
    res = decide(client, tenant, alert, decision="approve")
    assert res.status_code == 422
    assert "email_subject, email_body" in res.json()["detail"]
    assert len(queue) == 0


def test_edit_saves_the_supplied_fields(client, tenant, db, company, queue):
    alert = add_alert(db, company)
    res = decide(
        client,
        tenant,
        alert,
        decision="edit",
        email_to="campus@acme.test",
        email_body="Please confirm the joining date.",
    )
    assert res.status_code == 200
    body = res.json()
    assert body["state"] == "awaiting_review"
    assert body["email_to"] == "campus@acme.test"
    assert body["email_subject"] == "Confirming joining dates"
    assert body["email_body"] == "Please confirm the joining date."
    assert only_job(queue).payload == {
        "alert_id": alert.id,
        "decision": "edit",
        "email_to": "campus@acme.test",
        "email_subject": "Confirming joining dates",
        "email_body": "Please confirm the joining date.",
    }
    db.refresh(alert)
    assert alert.email_to == "campus@acme.test"
    assert alert.email_body == "Please confirm the joining date."
    assert alert.decided_by == tenant.officer.id


def test_reject_needs_no_address_and_carries_no_email(client, tenant, db, company, queue):
    alert = add_alert(db, company, email_to=None)
    res = decide(client, tenant, alert, decision="reject", email_to="hr@acme.test")
    assert res.status_code == 200
    assert res.json()["state"] == "awaiting_review"
    assert only_job(queue).payload == {
        "alert_id": alert.id,
        "decision": "reject",
        "email_to": None,
        "email_subject": None,
        "email_body": None,
    }
    db.refresh(alert)
    assert alert.email_to is None
    assert alert.decided_by == tenant.officer.id


@pytest.mark.parametrize(
    "state", ["investigating", "email_sent", "rejected", "dismissed", "failed"]
)
@pytest.mark.parametrize("action", ["decision", "dismiss"])
def test_only_alerts_awaiting_review_can_be_acted_on(
    client, tenant, db, company, queue, state, action
):
    alert = add_alert(db, company, state)
    body = {"decision": "approve"} if action == "decision" else {"note": "n"}
    res = client.post(f"{API}/alerts/{alert.id}/{action}", json=body, headers=tenant.headers)
    assert res.status_code == 409
    assert len(queue) == 0
    db.refresh(alert)
    assert alert.state == state
    assert alert.decided_by is None


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"decision": "send"},
        {"decision": "edit", "email_to": "not-an-address"},
        {"decision": "edit", "email_to": "a@b.test, c@d.test"},
        {"decision": "edit", "email_subject": "Hello\r\nBcc: x@y.test"},
        {"decision": "edit", "email_body": "   "},
    ],
)
def test_invalid_decision_bodies(client, tenant, db, company, queue, body):
    alert = add_alert(db, company)
    res = client.post(f"{API}/alerts/{alert.id}/decision", json=body, headers=tenant.headers)
    assert res.status_code == 422
    assert len(queue) == 0


def test_dismiss(client, tenant, db, company, queue):
    alert = add_alert(db, company)
    res = client.post(
        f"{API}/alerts/{alert.id}/dismiss", json={"note": "Old news"}, headers=tenant.headers
    )
    assert res.status_code == 200
    assert res.json()["state"] == "dismissed"
    job = only_job(queue)
    assert job.type == JobType.RESUME
    assert job.idempotency_key == f"resume:{alert.id}"
    assert job.payload == {
        "alert_id": alert.id,
        "decision": "reject",
        "email_to": None,
        "email_subject": None,
        "email_body": None,
    }
    db.refresh(alert)
    assert alert.state == "dismissed"
    assert alert.decision_note == "Old news"
    assert alert.decided_by == tenant.officer.id

    again = client.post(f"{API}/alerts/{alert.id}/dismiss", headers=tenant.headers)
    assert again.status_code == 409


def test_dismiss_without_a_body(client, tenant, db, company, queue):
    alert = add_alert(db, company)
    res = client.post(f"{API}/alerts/{alert.id}/dismiss", headers=tenant.headers)
    assert res.status_code == 200
    db.refresh(alert)
    assert alert.state == "dismissed" and alert.decision_note is None
    assert len(queue) == 1


def test_second_decision_is_refused_while_the_first_is_pending(client, tenant, db, company, queue):
    alert = add_alert(db, company)
    assert decide(client, tenant, alert, decision="approve").status_code == 200
    only_job(queue)

    again = decide(client, tenant, alert, decision="edit", email_body="Different text")
    assert again.status_code == 409
    assert queue.receive(max_jobs=5) == []
    db.refresh(alert)
    assert alert.email_body == "Could you confirm the joining date for our students?"


class BrokenQueue:
    def enqueue(self, job):
        raise RuntimeError("queue is down")


def test_decision_is_taken_back_when_its_job_cannot_be_queued(client, tenant, db, company, queue):
    alert = add_alert(db, company)
    client.app.dependency_overrides[get_queue] = lambda: BrokenQueue()
    assert decide(client, tenant, alert, decision="approve").status_code == 503
    db.refresh(alert)
    assert alert.decided_by is None and alert.state == "awaiting_review"

    client.app.dependency_overrides[get_queue] = lambda: queue
    assert decide(client, tenant, alert, decision="approve").status_code == 200
    assert only_job(queue).type == JobType.RESUME


def test_dismiss_succeeds_even_when_the_closing_job_cannot_be_queued(client, tenant, db, company):
    alert = add_alert(db, company)
    client.app.dependency_overrides[get_queue] = lambda: BrokenQueue()
    res = client.post(f"{API}/alerts/{alert.id}/dismiss", json={}, headers=tenant.headers)
    assert res.status_code == 200 and res.json()["state"] == "dismissed"


def test_a_decision_that_lost_the_race_is_refused(client, tenant, db, company, queue):
    alert = add_alert(db, company)
    # Another request records its decision after this one read the alert.
    original = alerts_api._require_awaiting_review

    def read_then_lose(found):
        original(found)
        with db.get_bind().begin() as other:
            other.execute(
                update(Alert).where(Alert.id == alert.id).values(decided_by=tenant.officer.id)
            )

    alerts_api._require_awaiting_review = read_then_lose
    try:
        res = decide(client, tenant, alert, decision="edit", email_body="Late edit")
    finally:
        alerts_api._require_awaiting_review = original
    assert res.status_code == 409
    assert queue.receive(max_jobs=5) == []
    db.refresh(alert)
    assert alert.email_body != "Late edit"
