"""`POST /api/v1/webhooks/{provider}`: verify, store once, queue once."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from monitoring_seed import NOW, add_college, add_company
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from offerkavach.api import webhooks
from offerkavach.contracts.domain import Job, JobType
from offerkavach.db.models import Alert, ChangeEvent, Company, Monitor
from offerkavach.db.session import get_db
from offerkavach.monitoring.sync import sync_monitors
from offerkavach.providers import signing
from offerkavach.providers.contextdev import ContextDevProvider
from offerkavach.providers.factory import get_provider
from offerkavach.providers.fake import FakeProvider
from offerkavach.queue.factory import get_queue
from offerkavach.queue.memory import MemoryQueue

URL = "/api/v1/webhooks/fake"


class Setup:
    def __init__(self, client: TestClient, queue: MemoryQueue, fake: FakeProvider, app: FastAPI):
        self.client, self.queue, self.fake, self.app = client, queue, fake, app

    def post(self, delivery, url: str = URL):
        return self.client.post(url, content=delivery.body, headers=delivery.headers)

    def jobs(self) -> list[Job]:
        return [received.job for received in self.queue.receive(max_jobs=50)]


@pytest.fixture
def setup(session_factory: sessionmaker[Session], fake: FakeProvider) -> Iterator[Setup]:
    app = FastAPI()
    app.include_router(webhooks.router, prefix="/api/v1/webhooks")
    queue = MemoryQueue()

    def override_db() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_queue] = lambda: queue
    app.dependency_overrides[get_provider] = lambda: fake
    with TestClient(app) as client:
        yield Setup(client, queue, fake, app)


@pytest.fixture
def monitor(db: Session, fake: FakeProvider) -> Monitor:
    college = add_college(db)
    add_company(db, college, "Zentrix Labs")
    sync_monitors(db, college.id, fake)
    db.commit()
    return db.scalars(select(Monitor)).one()


def events(db: Session) -> list[ChangeEvent]:
    db.expire_all()
    return list(db.scalars(select(ChangeEvent)))


def test_a_signed_change_is_stored_and_an_investigation_is_queued(setup, monitor, db):
    delivery = setup.fake.emit_change(
        monitor.external_id, "Layoffs reported", url="https://dailyledger.example/x", event_id="e1"
    )

    response = setup.post(delivery)

    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}
    [event] = events(db)
    assert event.company_id == monitor.company_id
    assert event.monitor_id == monitor.id
    assert (event.provider, event.external_event_id) == ("fake", "e1")
    assert event.summary == "Layoffs reported"
    assert event.url == "https://dailyledger.example/x"
    assert event.raw["monitor_id"] == monitor.external_id
    [job] = setup.jobs()
    assert job.type is JobType.INVESTIGATE
    assert job.idempotency_key == f"investigate:{monitor.company_id}:e1"
    assert job.payload == {
        "company_id": monitor.company_id,
        "change_event_id": event.id,
        "reason": "change_detected",
    }


def test_needs_no_officer_login_on_the_real_app(setup, monitor, session_factory):
    from offerkavach.main import app as real_app

    real_app.dependency_overrides.update(setup.app.dependency_overrides)
    try:
        with TestClient(real_app) as client:
            delivery = setup.fake.emit_change(monitor.external_id, event_id="e-real")
            response = client.post(URL, content=delivery.body, headers=delivery.headers)
    finally:
        for key in setup.app.dependency_overrides:
            real_app.dependency_overrides.pop(key, None)
    assert response.status_code == 200 and response.json() == {"status": "accepted"}


def start_investigation(db: Session, monitor: Monitor, event_id: str) -> None:
    """What the worker does when it takes the job: an alert with the job's key."""
    company = db.get(Company, monitor.company_id)
    db.add(
        Alert(
            college_id=company.college_id,
            company_id=company.id,
            idempotency_key=f"investigate:{company.id}:{event_id}",
        )
    )
    db.commit()


def test_a_replayed_webhook_is_acknowledged_but_does_nothing_more(setup, monitor, db):
    first = setup.fake.emit_change(monitor.external_id, "Layoffs reported", event_id="e1")
    assert setup.post(first).json() == {"status": "accepted"}
    assert len(setup.jobs()) == 1
    start_investigation(db, monitor, "e1")

    replay = setup.post(first)
    resigned = setup.post(setup.fake.emit_change(monitor.external_id, "Again", event_id="e1"))

    for response in (replay, resigned):
        assert response.status_code == 200
        assert response.json() == {"status": "duplicate"}
    assert len(events(db)) == 1
    assert setup.jobs() == []


def test_two_different_events_queue_two_jobs(setup, monitor, db):
    setup.post(setup.fake.emit_change(monitor.external_id, event_id="e1"))
    setup.post(setup.fake.emit_change(monitor.external_id, event_id="e2"))
    assert len(events(db)) == 2
    assert {job.idempotency_key.rsplit(":", 1)[1] for job in setup.jobs()} == {"e1", "e2"}


def test_a_bad_signature_is_refused_and_nothing_is_stored(setup, monitor, db):
    delivery = setup.fake.emit_change(monitor.external_id, event_id="e1", secret="not-the-secret")
    response = setup.post(delivery)
    assert response.status_code == 401
    assert events(db) == [] and setup.jobs() == []


def test_a_tampered_body_is_refused(setup, monitor, db):
    delivery = setup.fake.emit_change(monitor.external_id, "Calm", event_id="e1")
    body = delivery.body.replace(b"Calm", b"Fire")
    response = setup.client.post(URL, content=body, headers=delivery.headers)
    assert response.status_code == 401
    assert events(db) == []


def test_a_missing_signature_is_refused(setup, monitor, db):
    delivery = setup.fake.emit_change(monitor.external_id, event_id="e1")
    response = setup.client.post(URL, content=delivery.body)
    assert response.status_code == 401
    assert events(db) == []


def test_an_old_signature_is_refused(setup, monitor, db):
    delivery = setup.fake.emit_change(monitor.external_id, event_id="e1")
    old = int((NOW - timedelta(minutes=6)).timestamp())
    headers = {
        **delivery.headers,
        "X-Webhook-Signature": signing.sign(monitor.webhook_secret, delivery.body, timestamp=old),
    }
    assert setup.client.post(URL, content=delivery.body, headers=headers).status_code == 401
    assert events(db) == []


def test_an_unknown_monitor_looks_exactly_like_a_bad_signature(setup, monitor, db):
    unknown = setup.post(setup.fake.emit_change("fake-mon-does-not-exist", event_id="e1"))
    bad = setup.post(setup.fake.emit_change(monitor.external_id, event_id="e1", secret="wrong"))
    assert unknown.status_code == bad.status_code == 401
    assert unknown.json() == bad.json()
    assert unknown.headers.keys() == bad.headers.keys()
    assert events(db) == [] and setup.jobs() == []


def test_a_monitor_of_another_provider_with_the_same_id_does_not_match(setup, monitor, db):
    monitor.provider = "contextdev"
    db.commit()
    response = setup.post(setup.fake.emit_change(monitor.external_id, event_id="e1"))
    assert response.status_code == 401


def test_a_monitor_without_a_secret_accepts_nothing(setup, monitor, db):
    monitor.webhook_secret = None
    db.commit()
    for secret in ("", "anything"):
        delivery = setup.fake.emit_change(monitor.external_id, event_id="e1", secret=secret or None)
        assert setup.post(delivery).status_code == 401
    assert events(db) == []


def test_an_unknown_provider_is_not_found(setup, monitor):
    delivery = setup.fake.emit_change(monitor.external_id, event_id="e1")
    for name in ("contextdev", "exa", "FAKE"):
        assert setup.post(delivery, f"/api/v1/webhooks/{name}").status_code == 404
    assert setup.jobs() == []


def test_a_delivery_that_is_not_a_change_is_acknowledged_and_ignored(setup, monitor, db):
    response = setup.post(setup.fake.emit_heartbeat(monitor.external_id))
    assert response.status_code == 200
    assert response.json() == {"status": "ignored"}
    assert events(db) == [] and setup.jobs() == []


def test_a_change_for_a_switched_off_monitor_is_ignored(setup, monitor, db):
    monitor.active = False
    db.commit()
    response = setup.post(setup.fake.emit_change(monitor.external_id, event_id="e1"))
    assert response.status_code == 200 and response.json() == {"status": "ignored"}
    assert events(db) == [] and setup.jobs() == []


@pytest.mark.parametrize("body", [b"", b"not json", b"[1, 2]", b'{"type": "change"}'])
def test_a_body_that_cannot_be_read_is_a_bad_request(setup, monitor, body: bytes):
    response = setup.client.post(URL, content=body)
    assert response.status_code == 400
    assert setup.jobs() == []


def test_an_oversized_body_is_refused(setup, monitor, db):
    huge = b'{"type": "change", "pad": "' + b"x" * webhooks.MAX_BODY_BYTES + b'"}'
    assert setup.client.post(URL, content=huge).status_code == 413

    def chunks() -> Iterator[bytes]:  # no Content-Length, so the cap must count as it reads
        for _ in range(9):
            yield b"x" * (webhooks.MAX_BODY_BYTES // 8)

    assert setup.client.post(URL, content=chunks()).status_code == 413
    assert events(db) == []


def test_a_body_just_under_the_cap_is_read(setup, monitor):
    pad = "x" * (webhooks.MAX_BODY_BYTES - 200)
    body = json.dumps({"type": "heartbeat", "pad": pad}).encode()
    assert len(body) <= webhooks.MAX_BODY_BYTES
    assert setup.client.post(URL, content=body).json() == {"status": "ignored"}


class BrokenQueue(MemoryQueue):
    def __init__(self) -> None:
        super().__init__()
        self.broken = True

    def enqueue(self, job: Job) -> None:
        if self.broken:
            raise RuntimeError("queue is down")
        super().enqueue(job)


def test_if_the_job_cannot_be_queued_the_provider_is_told_to_retry(setup, monitor, db):
    queue = BrokenQueue()
    setup.app.dependency_overrides[get_queue] = lambda: queue
    delivery = setup.fake.emit_change(monitor.external_id, event_id="e1")

    failed = setup.post(delivery)

    assert failed.status_code == 503
    [event] = events(db)  # kept: the queue may have taken the job although it reported failure
    assert setup.post(delivery).status_code == 503  # still down, still asking for a retry

    queue.broken = False
    retried = setup.post(delivery)
    assert retried.status_code == 200 and retried.json() == {"status": "duplicate"}
    assert [e.id for e in events(db)] == [event.id]
    [job] = [received.job for received in queue.receive(max_jobs=50)]
    assert job.idempotency_key == f"investigate:{monitor.company_id}:e1"
    assert job.payload["change_event_id"] == event.id


class AcceptsThenTimesOut(MemoryQueue):
    """A queue that takes the message but reports a failure, as SQS can on a timeout."""

    def enqueue(self, job: Job) -> None:
        super().enqueue(job)
        raise TimeoutError("no response from the queue")


def test_a_job_the_queue_took_despite_reporting_failure_still_finds_its_event(setup, monitor, db):
    queue = AcceptsThenTimesOut()
    setup.app.dependency_overrides[get_queue] = lambda: queue
    delivery = setup.fake.emit_change(monitor.external_id, event_id="e1")

    assert setup.post(delivery).status_code == 503

    [job] = [received.job for received in queue.receive(max_jobs=50)]
    assert db.get(ChangeEvent, job.payload["change_event_id"]) is not None


def test_a_repeat_queues_the_job_again_until_an_alert_exists(setup, monitor, db):
    delivery = setup.fake.emit_change(monitor.external_id, event_id="e1")
    assert setup.post(delivery).json() == {"status": "accepted"}
    [first] = setup.jobs()

    assert setup.post(delivery).json() == {"status": "duplicate"}
    [second] = setup.jobs()
    assert second == first  # same key and payload, so the worker treats it as the same job

    start_investigation(db, monitor, "e1")
    assert setup.post(delivery).json() == {"status": "duplicate"}
    assert setup.jobs() == [] and len(events(db)) == 1


def test_a_repeat_signed_for_another_company_does_not_requeue_the_stored_event(
    setup, monitor, db, caplog
):
    other_college = add_college(db, "Other College")
    other_company = add_company(db, other_college, "Nimbus Kart")
    sync_monitors(db, other_college.id, setup.fake)
    db.commit()
    other = db.scalars(select(Monitor).where(Monitor.company_id == other_company.id)).one()

    assert setup.post(setup.fake.emit_change(monitor.external_id, event_id="e1")).json() == {
        "status": "accepted"
    }
    [first] = setup.jobs()
    assert first.payload["company_id"] == monitor.company_id

    # Correctly signed with the other monitor's own secret, but naming the stored event's id.
    response = setup.post(setup.fake.emit_change(other.external_id, event_id="e1"))

    assert response.status_code == 200 and response.json() == {"status": "ignored"}
    assert setup.jobs() == []  # no second investigation of the first company
    [event] = events(db)
    assert (event.company_id, event.monitor_id) == (monitor.company_id, monitor.id)
    assert "another company" in caplog.text

    # The company the event belongs to can still have it queued again.
    assert setup.post(setup.fake.emit_change(monitor.external_id, event_id="e1")).json() == {
        "status": "duplicate"
    }
    assert setup.jobs() == [first]


def test_a_repeat_from_another_monitor_of_the_same_company_is_an_ordinary_duplicate(setup, db):
    college = add_college(db)
    add_company(db, college, "Zentrix Labs", careers_url="https://zentrixlabs.example/careers")
    sync_monitors(db, college.id, setup.fake)
    db.commit()
    page, search = db.scalars(select(Monitor).order_by(Monitor.kind)).all()

    assert setup.post(setup.fake.emit_change(page.external_id, event_id="e1")).json() == {
        "status": "accepted"
    }
    [first] = setup.jobs()
    assert setup.post(setup.fake.emit_change(search.external_id, event_id="e1")).json() == {
        "status": "duplicate"
    }
    assert setup.jobs() == [first]


def test_a_context_dev_change_goes_through_the_same_route(setup, monitor, db):
    provider = ContextDevProvider(api_key="test-key-not-real", now=lambda: NOW)
    setup.app.dependency_overrides[get_provider] = lambda: provider
    monitor.provider, monitor.external_id, monitor.webhook_secret = "contextdev", "mon_1", "whsec_1"
    db.commit()
    payload = {
        "id": "evt_7f9a1c2e",
        "event": "change.detected",
        "created_at": "2027-01-01T05:59:58.000Z",
        "data": {
            "change": {
                "id": "chg_1",
                "monitor_id": "mon_1",
                "run_id": "run_1",
                "target_type": "search",
                "title": "Layoffs at Zentrix Labs",
                "summary": "Two outlets report 300 job cuts.",
                "detected_at": "2027-01-01T05:59:50.000Z",
                "url": "https://dailyledger.example/x",
            }
        },
    }
    body = json.dumps(payload).encode()
    headers = {
        "X-Context-Event": "change.detected",
        "X-Context-Id": "evt_7f9a1c2e",
        "X-Context-Signature": signing.sign("whsec_1", body, timestamp=int(NOW.timestamp())),
    }
    url = "/api/v1/webhooks/contextdev"

    assert setup.client.post(url, content=body, headers=headers).json() == {"status": "accepted"}
    assert setup.client.post(url, content=body, headers=headers).json() == {"status": "duplicate"}
    wrong = {**headers, "X-Context-Signature": signing.sign("whsec_2", body)}
    assert setup.client.post(url, content=body, headers=wrong).status_code == 401
    run = json.dumps({"id": "evt_2", "event": "run.completed", "data": {"change": None}}).encode()
    assert setup.client.post(url, content=run).json() == {"status": "ignored"}

    [event] = events(db)
    assert event.summary == "Layoffs at Zentrix Labs: Two outlets report 300 job cuts."
    assert event.detected_at.replace(tzinfo=None) == NOW.replace(
        tzinfo=None, minute=59, second=50, hour=5
    )
    job, repeat = setup.jobs()  # no alert yet, so the repeated delivery queued the job again
    assert repeat == job
    assert job.idempotency_key == f"investigate:{monitor.company_id}:evt_7f9a1c2e"
