from datetime import date

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from worker_support import NEWS_URL, STATEMENT_URL, DictStorage, RecordingSender, StatusRecorder

from offerkavach.agent import build_agent
from offerkavach.agent.testing import ScriptedChatModel, StubWebProvider
from offerkavach.db.models import Alert, Base, College, Company, Offer
from offerkavach.queue.memory import MemoryQueue
from offerkavach.worker.deps import WorkerDeps
from offerkavach.worker.loop import Worker


@pytest.fixture
def session_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def company_id(session_factory):
    with session_factory() as db:
        college = College(name="Test College")
        db.add(college)
        db.flush()
        company = Company(
            college_id=college.id,
            name="Acme",
            name_key="acme",
            domain="acme.example",
            hr_email="hr@acme.example",
        )
        db.add(company)
        db.flush()
        for role, count in (("Engineer", 12), ("Analyst", 5)):
            db.add(
                Offer(
                    college_id=college.id,
                    company_id=company.id,
                    role=role,
                    student_count=count,
                    joining_date=date(2027, 7, 1),
                    season="2026-27",
                )
            )
        db.commit()
        return company.id


@pytest.fixture
def provider():
    return StubWebProvider(
        pages={NEWS_URL: "Acme has pushed joining dates.", STATEMENT_URL: "Offers stand."}
    )


@pytest.fixture
def model():
    return ScriptedChatModel()


@pytest.fixture
def sender():
    return RecordingSender()


@pytest.fixture
def storage():
    return DictStorage()


@pytest.fixture
def status():
    return StatusRecorder()


@pytest.fixture
def synced():
    return []


@pytest.fixture
def deps(session_factory, provider, model, sender, storage, status, synced):
    def sync_monitors(db, college_id):
        synced.append(college_id)
        return {"created": 0}

    return WorkerDeps(
        session_factory=session_factory,
        agent=build_agent(provider=provider, model=model, checkpointer=InMemorySaver()),
        provider=provider,
        storage=storage,
        email_sender=sender,
        recompute_status=status,
        sync_monitors=sync_monitors,
    )


@pytest.fixture
def queue():
    return MemoryQueue()


@pytest.fixture
def worker(queue, deps):
    return Worker(queue, deps, wait_seconds=0, idle_sleep=0.01)


@pytest.fixture
def get_alert(session_factory):
    def _get(key="inv-1"):
        with session_factory() as db:
            return db.scalar(select(Alert).where(Alert.idempotency_key == key))

    return _get
