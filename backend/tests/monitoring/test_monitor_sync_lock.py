"""One monitor sync per college at a time.

The lock is a Postgres advisory lock, so the tests that need two real transactions run only
when `TEST_POSTGRES_URL` names a Postgres database the tests may create a schema in, e.g.

    docker run --rm -d -e POSTGRES_PASSWORD=test -p 55432:5432 postgres:17-alpine
    TEST_POSTGRES_URL=postgresql+psycopg://postgres:test@localhost:55432/postgres \\
        uv run pytest tests/monitoring/test_monitor_sync_lock.py

The rest run everywhere, on SQLite.
"""

from __future__ import annotations

import os
import threading
import uuid
from collections.abc import Iterator

import pytest
from monitoring_seed import NOW, add_college, add_company
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from offerkavach.contracts.ports import MonitorHandle, MonitorSpec
from offerkavach.db.models import Base, Monitor
from offerkavach.monitoring import sync
from offerkavach.monitoring.sync import college_lock_key, sync_monitors
from offerkavach.providers.fake import FakeProvider

CAREERS = "https://zentrixlabs.example/careers"
POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL", "")
needs_postgres = pytest.mark.skipif(not POSTGRES_URL, reason="TEST_POSTGRES_URL is not set")


class CountingProvider(FakeProvider):
    """Counts the calls that reach the provider."""

    def __init__(self) -> None:
        super().__init__(now=lambda: NOW)
        self.calls: list[str] = []

    def find_monitors(self, name: str) -> list[MonitorHandle]:
        self.calls.append("find")
        return super().find_monitors(name)

    def create_monitor(self, spec: MonitorSpec) -> MonitorHandle:
        self.calls.append("create")
        return super().create_monitor(spec)

    def delete_monitor(self, external_id: str) -> None:
        self.calls.append("delete")
        super().delete_monitor(external_id)


# ---------- everywhere ----------


def test_a_second_job_for_the_same_upload_finds_everything_in_place(session_factory):
    """The upload route can queue the sync twice when the queue's first answer is lost."""
    provider = CountingProvider()
    with session_factory() as db:
        college = add_college(db)
        add_company(db, college, "Zentrix Labs", careers_url=CAREERS)
        add_company(db, college, "Nimbus Kart")
        db.commit()
        college_id = college.id

    with session_factory() as db:  # the first job
        first = sync_monitors(db, college_id, provider)
        db.commit()
    assert (first["created"], first["unchanged"], first["errors"]) == (3, 0, [])
    provider.calls.clear()

    with session_factory() as db:  # the second job, in its own session as in the worker
        second = sync_monitors(db, college_id, provider)
        db.commit()

    assert (second["created"], second["deactivated"], second["unchanged"]) == (0, 0, 3)
    assert second["errors"] == []
    assert provider.calls == []  # the provider is not even asked
    assert len(provider.monitors) == 3


def test_a_sync_that_cannot_get_the_lock_does_nothing_and_asks_to_be_run_again(
    db: Session, monkeypatch: pytest.MonkeyPatch
):
    provider = CountingProvider()
    college = add_college(db)
    add_company(db, college, "Zentrix Labs")
    monkeypatch.setattr(sync, "_take_college_lock", lambda *args: False)

    result = sync_monitors(db, college.id, provider)

    assert (result["companies"], result["created"]) == (0, 0)
    [error] = result["errors"]
    assert error["action"] == "lock" and error["retryable"] is True
    assert college.id in error["message"]
    assert provider.calls == [] and db.scalars(select(Monitor)).all() == []


def test_sqlite_is_not_locked(db: Session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(db, "scalar", lambda *args, **kwargs: pytest.fail("no statement wanted"))
    assert sync._take_college_lock(db, "c1", 0.0) is True


class PostgresSession:
    """Just enough of a session to answer the lock statement with canned values."""

    def __init__(self, answers: list[bool]) -> None:
        self.answers = answers
        self.statements: list[str] = []

    def get_bind(self):
        return create_engine("postgresql+psycopg://unused@localhost/unused")  # never connects

    def scalar(self, statement):
        self.statements.append(str(statement.compile(compile_kwargs={"literal_binds": True})))
        return self.answers.pop(0)


def test_the_lock_is_asked_for_again_until_it_is_free(monkeypatch: pytest.MonkeyPatch):
    waits: list[float] = []
    monkeypatch.setattr(sync.time, "sleep", waits.append)
    session = PostgresSession([False, False, True])

    assert sync._take_college_lock(session, "c1", 60.0) is True

    assert waits == [sync.LOCK_POLL_SECONDS] * 2
    wanted = f"SELECT pg_try_advisory_xact_lock({college_lock_key('c1')})"
    assert len(session.statements) == 3
    assert all(statement.startswith(wanted) for statement in session.statements)


def test_the_wait_for_the_lock_ends(monkeypatch: pytest.MonkeyPatch):
    clock = iter([0.0, 0.0, 30.0, 61.0])
    monkeypatch.setattr(sync.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(sync.time, "sleep", lambda seconds: None)
    session = PostgresSession([False] * 3)

    assert sync._take_college_lock(session, "c1", 60.0) is False
    assert session.answers == []  # tried at 0 s, 0 s and 30 s, gave up at 61 s


def test_lock_keys_fit_a_postgres_bigint_and_differ_by_college():
    keys = {college_lock_key(f"college-{n}") for n in range(200)}
    assert len(keys) == 200
    assert all(-(2**63) <= key < 2**63 for key in keys)
    assert college_lock_key("college-1") == college_lock_key("college-1")


# ---------- Postgres ----------


@pytest.fixture
def pg_sessions(monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    schema = f"sync_lock_{uuid.uuid4().hex[:12]}"
    admin = create_engine(POSTGRES_URL)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(POSTGRES_URL, connect_args={"options": f"-csearch_path={schema}"})
    Base.metadata.create_all(engine)
    monkeypatch.setattr(sync, "LOCK_POLL_SECONDS", 0.05)
    try:
        yield sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


class MeetingProvider(CountingProvider):
    """Holds each lookup until a second sync is looking too (or half a second has passed).

    Without a lock both syncs are therefore certain to look before either creates, which is the
    race. With the lock the second sync never gets as far as a lookup while the first runs.
    """

    def __init__(self) -> None:
        super().__init__()
        self.meeting = threading.Barrier(2)

    def _new_monitor_identity(self, spec: MonitorSpec) -> tuple[str, str]:
        # A new id for every create, as a real provider gives; the fake's depend on the spec.
        return f"mon-{uuid.uuid4().hex}", f"whsec_{uuid.uuid4().hex}"

    def find_monitors(self, name: str) -> list[MonitorHandle]:
        found = super().find_monitors(name)
        try:
            self.meeting.wait(timeout=0.5)
        except threading.BrokenBarrierError:
            pass
        return found


def run_two_syncs_at_once(pg_sessions, college_id: str, provider) -> list[dict]:
    results: list[dict] = []
    failures: list[BaseException] = []

    def job() -> None:
        try:
            with pg_sessions() as db:
                result = sync_monitors(db, college_id, provider)
                db.commit()
            results.append(result)
        except BaseException as exc:  # reported by the test thread
            failures.append(exc)

    threads = [threading.Thread(target=job) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert failures == [] and len(results) == 2
    return results


def seed_college(pg_sessions) -> str:
    with pg_sessions() as db:
        college = add_college(db)
        add_company(db, college, "Zentrix Labs", careers_url=CAREERS)
        db.commit()
        return college.id


@needs_postgres
def test_two_syncs_at_once_create_each_monitor_once(pg_sessions):
    college_id = seed_college(pg_sessions)
    provider = MeetingProvider()

    results = run_two_syncs_at_once(pg_sessions, college_id, provider)

    assert sorted((r["created"], r["unchanged"]) for r in results) == [(0, 2), (2, 0)]
    assert all(r["errors"] == [] for r in results)
    assert provider.calls.count("create") == 2 and len(provider.monitors) == 2
    with pg_sessions() as db:
        assert db.scalar(select(func.count()).select_from(Monitor)) == 2


@needs_postgres
def test_without_the_lock_the_same_two_syncs_create_every_monitor_twice(pg_sessions, monkeypatch):
    """Shows that the test above can fail: this is what the lock prevents."""
    monkeypatch.setattr(sync, "_take_college_lock", lambda *args: True)
    college_id = seed_college(pg_sessions)
    provider = MeetingProvider()

    results = run_two_syncs_at_once(pg_sessions, college_id, provider)

    assert [r["created"] for r in results] == [2, 2]
    assert len(provider.monitors) == 4


@needs_postgres
def test_a_sync_gives_up_while_another_transaction_holds_the_colleges_lock(pg_sessions):
    college_id = seed_college(pg_sessions)
    provider = CountingProvider()
    with pg_sessions() as holder:
        holder.execute(select(func.pg_advisory_xact_lock(college_lock_key(college_id))))

        with pg_sessions() as db:
            busy = sync_monitors(db, college_id, provider, lock_wait_seconds=0.2)
        assert [e["action"] for e in busy["errors"]] == ["lock"] and provider.calls == []

        with pg_sessions() as db:  # another college is not held up
            other = add_college(db, "Other College")
            add_company(db, other, "Nimbus Kart")
            assert sync_monitors(db, other.id, provider, lock_wait_seconds=0.2)["created"] == 1
            db.commit()

        holder.commit()  # the lock goes with the transaction

    with pg_sessions() as db:
        assert sync_monitors(db, college_id, provider, lock_wait_seconds=0.2)["created"] == 2
