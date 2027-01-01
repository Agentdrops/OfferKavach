from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from offerkavach.contracts.domain import Job, JobType
from offerkavach.db.models import Base
from offerkavach.main import app
from offerkavach.queue.memory import MemoryQueue


def test_healthz():
    assert TestClient(app).get("/healthz").json() == {"status": "ok"}


def test_models_create_on_sqlite():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    assert "alerts" in Base.metadata.tables


def test_memory_queue_roundtrip():
    q = MemoryQueue()
    q.enqueue(Job(type=JobType.INVESTIGATE, idempotency_key="k1", payload={"company_id": "c"}))
    [received] = q.receive()
    q.nack(received.receipt)
    [again] = q.receive()
    assert again.job.idempotency_key == "k1"
    q.ack(again.receipt)
    assert q.receive() == []
