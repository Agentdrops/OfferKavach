"""Fixtures for monitor sync and webhook tests: SQLite in memory and a fixed-clock fake provider."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from monitoring_seed import NOW
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from offerkavach.config import get_settings
from offerkavach.db.models import Base
from offerkavach.providers.fake import FakeProvider


@pytest.fixture
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def db(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as session:
        yield session


@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider(now=lambda: NOW)


@pytest.fixture(autouse=True)
def public_url(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("PUBLIC_API_BASE_URL", "https://api.college.example/")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
