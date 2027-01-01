"""Ports: the interfaces the app depends on. Adapters live in providers/, queue/, email/, storage.

Frozen contract: see docs/superpowers/specs. Everything here is synchronous.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal, Protocol, runtime_checkable

from offerkavach.contracts.domain import Job

# ---------- web intelligence (Context.dev today; Exa, Firecrawl later) ----------


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    snippet: str = ""
    source_name: str = ""
    published_at: datetime | None = None


@dataclass(frozen=True)
class ScrapedPage:
    url: str
    title: str
    markdown: str
    fetched_at: datetime


MonitorKind = Literal["page", "sitemap", "search"]


@dataclass(frozen=True)
class MonitorSpec:
    """What to watch. `target` is a URL for page and sitemap, a query for search."""

    kind: MonitorKind
    target: str
    name: str
    instructions: str | None = None
    webhook_url: str | None = None
    schedule_hours: int = 24


@dataclass(frozen=True)
class MonitorHandle:
    external_id: str
    webhook_secret: str | None = None


@dataclass(frozen=True)
class ChangeNotification:
    """A provider webhook, normalised."""

    external_event_id: str
    monitor_external_id: str
    summary: str
    url: str | None = None
    detected_at: datetime | None = None
    raw: dict = field(default_factory=dict)


class ProviderError(Exception):
    """Raised by adapters for provider failures. `retryable` guides the worker."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@runtime_checkable
class WebIntelProvider(Protocol):
    name: str

    def search_news(
        self,
        query: str,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        """News results. `until` must be honoured strictly: the backtest relies on it."""
        ...

    def search_web(self, query: str, *, limit: int = 10) -> list[SearchResult]: ...

    def scrape(self, url: str) -> ScrapedPage: ...

    def create_monitor(self, spec: MonitorSpec) -> MonitorHandle: ...

    def delete_monitor(self, external_id: str) -> None: ...

    def verify_webhook(self, headers: Mapping[str, str], body: bytes, secret: str) -> bool: ...

    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> ChangeNotification | None:
        """Return None for events that are not a detected change (heartbeats, run status)."""
        ...


# ---------- queue ----------


@dataclass(frozen=True)
class ReceivedJob:
    job: Job
    receipt: str


class JobQueue(Protocol):
    def enqueue(self, job: Job) -> None: ...

    def receive(self, *, max_jobs: int = 1, wait_seconds: int = 10) -> list[ReceivedJob]: ...

    def ack(self, receipt: str) -> None: ...

    def nack(self, receipt: str) -> None:
        """Make the job visible again for retry."""
        ...


# ---------- email ----------


@dataclass(frozen=True)
class OutgoingEmail:
    to: str
    subject: str
    body: str
    reply_to: str | None = None


class EmailSender(Protocol):
    def send(self, email: OutgoingEmail) -> str:
        """Send and return a provider message id."""
        ...


# ---------- object storage ----------


class ObjectStorage(Protocol):
    def put(self, key: str, data: bytes, *, content_type: str = "text/plain") -> None: ...

    def get(self, key: str) -> bytes: ...

    def url_for(self, key: str, *, expires_seconds: int = 3600) -> str: ...
