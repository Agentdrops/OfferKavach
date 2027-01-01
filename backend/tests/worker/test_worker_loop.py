import os
import signal
import threading
import time

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from sqlalchemy.exc import OperationalError
from worker_support import investigate_job, investigation_script, resume_job

from offerkavach.contracts.domain import AlertState, Job, JobType
from offerkavach.contracts.ports import ProviderError, ReceivedJob
from offerkavach.email.errors import EmailSendError
from offerkavach.queue.sqs import SqsReceivedJob
from offerkavach.worker import loop as loop_module
from offerkavach.worker.errors import (
    DecisionNotApplicableError,
    PermanentJobError,
    RetryableJobError,
    is_retryable,
)
from offerkavach.worker.loop import Worker, install_signal_handlers


class StatusError(Exception):
    def __init__(self, status_code):
        super().__init__(f"http {status_code}")
        self.status_code = status_code


def _client_error(code, status):
    return ClientError(
        {"Error": {"Code": code, "Message": code}, "ResponseMetadata": {"HTTPStatusCode": status}},
        "SendEmail",
    )


def _wrapped(cause):
    try:
        try:
            raise cause
        except Exception as inner:
            raise RuntimeError("wrapped") from inner
    except RuntimeError as outer:
        return outer


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (RetryableJobError("x"), True),
        (PermanentJobError("x"), False),
        (DecisionNotApplicableError("x"), False),
        (ProviderError("x", retryable=True), True),
        (ProviderError("x"), False),
        (EmailSendError("x", retryable=True), True),
        (EmailSendError("x"), False),
        (ConnectionError("x"), True),
        (TimeoutError("x"), True),
        (StatusError(429), True),
        (StatusError(529), True),
        (StatusError(400), False),
        (_client_error("ThrottlingException", 400), True),
        (_client_error("AccessDenied", 403), False),
        (EndpointConnectionError(endpoint_url="https://sqs.example"), True),
        (OperationalError("select 1", {}, Exception("server closed the connection")), True),
        (_wrapped(ProviderError("x", retryable=True)), True),
        (ValueError("x"), False),
        (KeyError("x"), False),
    ],
)
def test_is_retryable(exc, expected):
    assert is_retryable(exc) is expected


def test_missing_company_is_dropped_without_retry(worker, queue, model):
    queue.enqueue(investigate_job("no-such-company"))
    assert worker.run_once() == 1
    assert len(queue) == 0
    assert model.requests == []


def test_invalid_payload_is_dropped(worker, queue):
    queue.enqueue(Job(type=JobType.INVESTIGATE, idempotency_key="bad", payload={}))
    queue.enqueue(Job(type=JobType.RESUME, idempotency_key="bad2", payload={"alert_id": "a"}))
    assert worker.run_once() == 1
    assert worker.run_once() == 1
    assert len(queue) == 0


def test_agent_failure_marks_the_alert_failed(worker, queue, model, company_id, get_alert):
    # An empty script: the model raises on its first call, which is not a retryable error.
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    alert = get_alert()
    assert alert.state == AlertState.FAILED.value
    assert "ScriptExhaustedError" in alert.error
    assert len(queue) == 0

    # A failed alert is past `investigating`: redelivery does not run the agent again.
    calls = len(model.requests)
    model.queue(*investigation_script())
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    assert len(model.requests) == calls
    assert get_alert().state == AlertState.FAILED.value


def test_retryable_failure_gives_up_after_max_attempts(
    queue, deps, company_id, get_alert, monkeypatch
):
    worker = Worker(queue, deps, max_attempts=3, wait_seconds=0)
    attempts = []

    def always_down(agent, thread_id, brief):
        attempts.append(thread_id)
        raise ProviderError("provider down", retryable=True)

    monkeypatch.setattr("offerkavach.worker.handlers.runner.run_investigation", always_down)
    queue.enqueue(investigate_job(company_id))

    worker.run_once()
    worker.run_once()
    assert get_alert().state == AlertState.INVESTIGATING.value
    assert len(queue) == 1

    worker.run_once()
    alert = get_alert()
    assert len(attempts) == 3
    assert len(set(attempts)) == 3  # a fresh thread each time
    assert alert.state == AlertState.FAILED.value
    assert "provider down" in alert.error
    assert len(queue) == 0


def test_queue_reported_receive_count_is_used(queue, deps, company_id, get_alert, monkeypatch):
    worker = Worker(queue, deps, max_attempts=4, wait_seconds=0)

    def down(agent, thread_id, brief):
        raise ProviderError("provider down", retryable=True)

    monkeypatch.setattr("offerkavach.worker.handlers.runner.run_investigation", down)
    acked, nacked = [], []
    monkeypatch.setattr(queue, "ack", acked.append)
    monkeypatch.setattr(queue, "nack", nacked.append)

    job = investigate_job(company_id)
    worker.process(SqsReceivedJob(job=job, receipt="r1", receive_count=1))
    assert (acked, nacked) == ([], ["r1"])
    worker.process(SqsReceivedJob(job=job, receipt="r4", receive_count=4))
    assert acked == ["r4"]
    assert get_alert().state == AlertState.FAILED.value


def test_failure_does_not_overwrite_a_finished_alert(
    worker, queue, model, company_id, get_alert, sender, monkeypatch
):
    model.queue(*investigation_script())
    queue.enqueue(investigate_job(company_id))
    worker.run_once()
    alert = get_alert()
    queue.enqueue(resume_job(alert.id, "approve"))
    worker.run_once()
    assert get_alert().state == AlertState.EMAIL_SENT.value

    def boom(job, deps):
        raise ValueError("unexpected")

    monkeypatch.setitem(loop_module.HANDLERS, JobType.RESUME, boom)
    queue.enqueue(resume_job(alert.id, "approve", key="res-2"))
    worker.run_once()
    assert get_alert().state == AlertState.EMAIL_SENT.value
    assert get_alert().error is None


def test_job_stays_unacked_when_the_failure_cannot_be_recorded(
    worker, queue, company_id, monkeypatch
):
    monkeypatch.setattr(
        "offerkavach.worker.loop.mark_alert_failed",
        lambda *a, **k: (_ for _ in ()).throw(OperationalError("update", {}, Exception("db"))),
    )
    queue.enqueue(Job(type=JobType.INVESTIGATE, idempotency_key="bad", payload={}))
    worker.run_once()
    assert len(queue) == 1


def test_sync_monitors_job(worker, queue, synced):
    queue.enqueue(
        Job(type=JobType.SYNC_MONITORS, idempotency_key="sync-1", payload={"college_id": "col-1"})
    )
    assert worker.run_once() == 1
    assert synced == ["col-1"]
    assert len(queue) == 0


def test_sync_monitors_retryable_failure_is_nacked(queue, deps, monkeypatch):
    def down(db, college_id):
        raise ProviderError("down", retryable=True)

    deps._sync_monitors = down
    worker = Worker(queue, deps, wait_seconds=0)
    queue.enqueue(
        Job(type=JobType.SYNC_MONITORS, idempotency_key="sync-1", payload={"college_id": "c"})
    )
    worker.run_once()
    assert len(queue) == 1


def test_run_forever_stops_when_asked(worker, queue, synced):
    queue.enqueue(
        Job(type=JobType.SYNC_MONITORS, idempotency_key="sync-1", payload={"college_id": "c"})
    )
    thread = threading.Thread(target=worker.run_forever)
    thread.start()
    deadline = time.monotonic() + 5
    while not synced and time.monotonic() < deadline:
        time.sleep(0.01)
    worker.stop()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert synced == ["c"]


def test_loop_survives_a_queue_error(deps):
    class BrokenQueue:
        calls = 0

        def receive(self, *, max_jobs=1, wait_seconds=10):
            self.calls += 1
            if self.calls == 1:
                raise ConnectionError("queue unreachable")
            worker.stop()
            return []

    broken = BrokenQueue()
    worker = Worker(broken, deps, wait_seconds=0, idle_sleep=0.01)
    worker.run_forever()
    assert broken.calls == 2


def test_sigterm_finishes_the_job_in_hand_then_stops(queue, deps):
    handled = []

    class SlowQueue:
        def receive(self, *, max_jobs=1, wait_seconds=10):
            job = Job(type=JobType.SYNC_MONITORS, idempotency_key="s", payload={"college_id": "c"})
            return [ReceivedJob(job=job, receipt="r")]

        def ack(self, receipt):
            handled.append(receipt)

        def nack(self, receipt):
            raise AssertionError("should not nack")

    def sync(db, college_id):
        os.kill(os.getpid(), signal.SIGTERM)  # arrives while the job is running
        time.sleep(0.05)

    deps._sync_monitors = sync
    worker = Worker(SlowQueue(), deps, wait_seconds=0, idle_sleep=0.01)
    previous = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT)}
    try:
        install_signal_handlers(worker)
        worker.run_forever()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    assert handled == ["r"]  # the job was completed and acknowledged exactly once
    assert worker.stopping
