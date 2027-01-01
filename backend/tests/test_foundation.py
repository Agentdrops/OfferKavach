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


def test_email_draft_recipient_must_be_one_plausible_address():
    from offerkavach.contracts.domain import EmailDraft

    def to(value):
        return EmailDraft(to=value, subject="s", body="b").to

    assert to(" hr@acme.example ") == "hr@acme.example"
    assert to("hr@acme.example, boss@acme.example") is None
    assert to("Acme HR <hr@acme.example>") is None
    assert to("not an address") is None
    assert to("a" * 320 + "@acme.example") is None
    assert to(None) is None


def test_stub_provider_honours_the_news_date_bounds():
    from datetime import UTC, date, datetime

    from offerkavach.agent.testing import StubWebProvider
    from offerkavach.contracts.ports import SearchResult

    def item(day):
        when = datetime(2026, 12, day, 12, tzinfo=UTC) if day else None
        return SearchResult(title=f"n{day}", url=f"https://n.example/{day}", published_at=when)

    stub = StubWebProvider(news=[item(1), item(10), item(20), item(None)])
    found = stub.search_news("x", since=date(2026, 12, 5), until=date(2026, 12, 15))
    assert [r.title for r in found] == ["n10"]
