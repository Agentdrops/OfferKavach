from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from offerkavach.contracts.domain import Job, JobType
from offerkavach.worker.errors import RetryableJobError
from offerkavach.worker.handlers import handle_sync_monitors


def _deps(summary):
    db = SimpleNamespace(commits=0)
    db.commit = lambda: setattr(db, "commits", db.commits + 1)

    @contextmanager
    def session():
        yield db

    return SimpleNamespace(session=session, sync_monitors=lambda _db, _college: summary), db


JOB = Job(
    type=JobType.SYNC_MONITORS, idempotency_key="sync_monitors:c1:d", payload={"college_id": "c1"}
)


def test_sync_with_a_retryable_failure_saves_progress_then_asks_for_a_retry():
    deps, db = _deps({"created": 1, "errors": [{"company": "Acme", "retryable": True}]})
    with pytest.raises(RetryableJobError):
        handle_sync_monitors(JOB, deps)
    assert db.commits == 1


def test_sync_with_only_permanent_failures_is_not_retried():
    deps, db = _deps({"created": 0, "errors": [{"company": "Acme", "retryable": False}]})
    handle_sync_monitors(JOB, deps)
    assert db.commits == 1
