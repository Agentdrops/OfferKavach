"""What the handlers need from outside. Everything is resolved lazily so tests can pass fakes."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from offerkavach.contracts.ports import EmailSender, ObjectStorage, WebIntelProvider


class WorkerDeps:
    def __init__(
        self,
        *,
        session_factory: Callable[[], Session] | None = None,
        agent: Any = None,
        provider: WebIntelProvider | None = None,
        storage: ObjectStorage | None = None,
        email_sender: EmailSender | None = None,
        recompute_status: Callable[..., Any] | None = None,
        sync_monitors: Callable[..., Any] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._agent = agent
        self._provider = provider
        self._storage = storage
        self._email_sender = email_sender
        self._recompute_status = recompute_status
        self._sync_monitors = sync_monitors
        self._clock = clock or (lambda: datetime.now(UTC))

    def now(self) -> datetime:
        return self._clock()

    def session(self) -> Session:
        if self._session_factory is None:
            from offerkavach.db.session import get_sessionmaker

            self._session_factory = get_sessionmaker()
        return self._session_factory()

    @property
    def provider(self) -> WebIntelProvider:
        if self._provider is None:
            from offerkavach.providers.factory import get_provider

            self._provider = get_provider()
        return self._provider

    @property
    def storage(self) -> ObjectStorage:
        if self._storage is None:
            from offerkavach.storage.factory import get_storage

            self._storage = get_storage()
        return self._storage

    @property
    def email_sender(self) -> EmailSender:
        if self._email_sender is None:
            from offerkavach.email.factory import get_email_sender

            self._email_sender = get_email_sender()
        return self._email_sender

    @property
    def agent(self) -> Any:
        """The compiled agent, built once per process on first use."""
        if self._agent is None:
            from offerkavach.agent import build_agent

            self._agent = build_agent(provider=self.provider)
        return self._agent

    def recompute_status(self, db: Session, company_id: str, *, now: datetime | None = None) -> Any:
        if self._recompute_status is None:
            from offerkavach.services.status import recompute_company_status

            self._recompute_status = recompute_company_status
        return self._recompute_status(db, company_id, now=now)

    def sync_monitors(self, db: Session, college_id: str) -> Any:
        if self._sync_monitors is None:
            from offerkavach.monitoring.sync import sync_monitors

            self._sync_monitors = sync_monitors
        return self._sync_monitors(db, college_id)
