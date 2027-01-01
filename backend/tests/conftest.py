"""Shared fixtures: in-memory SQLite, a fake queue and storage, and an API client.

Nothing here is autouse, so other test modules are unaffected unless they ask for a fixture.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from offerkavach.api import alerts, auth, companies, dashboard, evidence, offers
from offerkavach.auth.passwords import hash_password
from offerkavach.auth.tokens import create_access_token
from offerkavach.config import get_settings
from offerkavach.db.models import Base, College, Officer
from offerkavach.db.session import get_db
from offerkavach.queue.factory import get_queue
from offerkavach.queue.memory import MemoryQueue
from offerkavach.storage.factory import get_storage

TEST_PASSWORD = "correct horse battery staple"
API = "/api/v1"


class FakeStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, data: bytes, *, content_type: str = "text/plain") -> None:
        self.objects[key] = data

    def get(self, key: str) -> bytes:
        return self.objects[key]

    def url_for(self, key: str, *, expires_seconds: int = 3600) -> str:
        return f"https://storage.test/{key}"


@dataclass
class Tenant:
    """One college with one officer and a ready Authorization header."""

    college: College
    officer: Officer
    headers: dict[str, str]


@pytest.fixture
def settings_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("ENV", "test")
    monkeypatch.setenv("JWT_SECRET", "test-secret-that-is-long-enough-for-hs256")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def engine() -> Iterator[Engine]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def db(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as session:
        yield session


@pytest.fixture
def queue() -> MemoryQueue:
    return MemoryQueue()


@pytest.fixture
def storage() -> FakeStorage:
    return FakeStorage()


@pytest.fixture
def client(
    settings_env: None,
    session_factory: sessionmaker[Session],
    queue: MemoryQueue,
    storage: FakeStorage,
) -> Iterator[TestClient]:
    """The API routers on a fresh app, mounted as in offerkavach.main, with fakes wired in."""
    app = FastAPI()
    app.include_router(auth.router, prefix=f"{API}/auth")
    app.include_router(offers.router, prefix=f"{API}/offers")
    app.include_router(companies.router, prefix=f"{API}/companies")
    app.include_router(alerts.router, prefix=f"{API}/alerts")
    app.include_router(dashboard.router, prefix=f"{API}/dashboard")
    app.include_router(evidence.router, prefix=f"{API}/evidence")

    def _get_db() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_queue] = lambda: queue
    app.dependency_overrides[get_storage] = lambda: storage
    with TestClient(app) as test_client:
        yield test_client


def make_tenant(db: Session, name: str, email: str) -> Tenant:
    college = College(name=name)
    db.add(college)
    db.flush()
    officer = Officer(
        college_id=college.id,
        email=email,
        name=f"{name} officer",
        password_hash=_password_hash(),
    )
    db.add(officer)
    db.commit()
    token = create_access_token(officer.id)
    return Tenant(college=college, officer=officer, headers={"Authorization": f"Bearer {token}"})


_HASH_CACHE: list[str] = []


def _password_hash() -> str:
    # argon2 is slow on purpose; hash the shared test password once per run.
    if not _HASH_CACHE:
        _HASH_CACHE.append(hash_password(TEST_PASSWORD))
    return _HASH_CACHE[0]


@pytest.fixture
def tenant(settings_env: None, db: Session) -> Tenant:
    return make_tenant(db, "Alpha College", "officer@alpha.test")


@pytest.fixture
def other_tenant(settings_env: None, db: Session) -> Tenant:
    return make_tenant(db, "Beta College", "officer@beta.test")
