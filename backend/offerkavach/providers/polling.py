"""Monitoring for providers that have search and scrape but no native monitors.

`PollingMonitorMixin` supplies `create_monitor`, `delete_monitor`, `verify_webhook` and
`parse_webhook`, plus `poll_monitor`, which re-runs the search (or re-reads the page), compares
with what it saw last time and returns a signed delivery in the same shape a native provider
would POST to `/api/v1/webhooks/<name>`. The host class only needs `name`, `search_news` and
`scrape`.

Monitor state lives in `self.monitor_store`, a plain mapping. The default is an in-memory dict,
which is right for the fake and for tests. A real adapter must pass a durable mapping and needs a
scheduled job that calls `poll_monitor`; see README.md for what that takes.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from offerkavach.contracts.ports import (
    ChangeNotification,
    MonitorHandle,
    MonitorSpec,
    ProviderError,
    ScrapedPage,
    SearchResult,
)
from offerkavach.providers import signing

SIGNATURE_HEADER = "X-Webhook-Signature"
EVENT_ID_HEADER = "X-Webhook-Id"
CHANGE_TYPE = "change"
HEARTBEAT_TYPE = "heartbeat"


@dataclass
class PolledMonitor:
    """Everything kept for one monitor. A durable `monitor_store` must save every field."""

    spec: MonitorSpec
    secret: str
    baseline_taken: bool = False
    seen_urls: set[str] = field(default_factory=set)
    content_hash: str | None = None
    changes_reported: int = 0  # page changes reported so far; part of the next event id


@dataclass(frozen=True)
class SignedDelivery:
    """A webhook request ready to POST: `headers` and the exact `body` bytes that were signed."""

    headers: dict[str, str]
    body: bytes


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class PollingMonitorMixin:
    name: str
    monitor_store: MutableMapping[str, PolledMonitor]
    webhook_tolerance_seconds: int = signing.DEFAULT_TOLERANCE_SECONDS
    _clock: Callable[[], datetime]

    # supplied by the host adapter
    def search_news(
        self,
        query: str,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        raise NotImplementedError

    def scrape(self, url: str) -> ScrapedPage:
        raise NotImplementedError

    def _polling_now(self) -> datetime:
        clock = getattr(self, "_clock", None)
        return clock() if clock else datetime.now(UTC)

    def _monitors(self) -> MutableMapping[str, PolledMonitor]:
        if getattr(self, "monitor_store", None) is None:
            self.monitor_store = {}
        return self.monitor_store

    def _new_monitor_identity(self, spec: MonitorSpec) -> tuple[str, str]:
        """(external id, signing secret). Random by default; the fake overrides it."""
        return f"{self.name}-mon-{uuid.uuid4().hex}", f"whsec_{secrets.token_hex(24)}"

    # ---------- WebIntelProvider: monitors ----------

    def create_monitor(self, spec: MonitorSpec) -> MonitorHandle:
        if spec.kind not in ("search", "page", "sitemap"):
            raise ProviderError(f"{self.name} does not support monitor kind {spec.kind!r}")
        external_id, secret = self._new_monitor_identity(spec)
        self._monitors()[external_id] = PolledMonitor(spec=spec, secret=secret)
        return MonitorHandle(external_id=external_id, webhook_secret=secret)

    def delete_monitor(self, external_id: str) -> None:
        self._monitors().pop(external_id, None)

    def find_monitors(self, name: str) -> list[MonitorHandle]:
        """Monitors with exactly this name. Optional capability that monitor sync looks for."""
        return [
            MonitorHandle(external_id=external_id, webhook_secret=monitor.secret)
            for external_id, monitor in self._monitors().items()
            if monitor.spec.name == name
        ]

    # ---------- WebIntelProvider: webhooks ----------

    def verify_webhook(self, headers: Mapping[str, str], body: bytes, secret: str) -> bool:
        return signing.verify(
            signing.get_header(headers, SIGNATURE_HEADER),
            body,
            secret,
            now=self._polling_now().timestamp(),
            tolerance_seconds=self.webhook_tolerance_seconds,
        )

    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> ChangeNotification | None:
        """Normalise a delivery. Raises a non-retryable `ProviderError` for a malformed body."""
        try:
            payload = json.loads(body)
        except ValueError as exc:
            raise ProviderError(f"{self.name} webhook: body is not JSON") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("type"), str):
            raise ProviderError(f"{self.name} webhook: missing type")
        if payload["type"] != CHANGE_TYPE:
            return None
        event_id, monitor_id = payload.get("id"), payload.get("monitor_id")
        if not (isinstance(event_id, str) and event_id):
            raise ProviderError(f"{self.name} webhook: change without id")
        if not (isinstance(monitor_id, str) and monitor_id):
            raise ProviderError(f"{self.name} webhook: change without monitor_id")
        url = payload.get("url")
        return ChangeNotification(
            external_event_id=event_id,
            monitor_external_id=monitor_id,
            summary=str(payload.get("summary") or ""),
            url=url if isinstance(url, str) and url else None,
            detected_at=_parse_datetime(payload.get("detected_at")),
            raw=payload,
        )

    # ---------- building deliveries ----------

    def build_delivery(
        self,
        monitor_external_id: str,
        secret: str,
        *,
        summary: str = "",
        url: str | None = None,
        event_id: str | None = None,
        event_type: str = CHANGE_TYPE,
        data: dict | None = None,
    ) -> SignedDelivery:
        now = self._polling_now()
        payload = {
            "id": event_id or f"evt-{uuid.uuid4().hex}",
            "type": event_type,
            "monitor_id": monitor_external_id,
            "summary": summary,
            "url": url,
            "detected_at": now.isoformat(),
            "data": data or {},
        }
        body = json.dumps(payload, sort_keys=True).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            SIGNATURE_HEADER: signing.sign(secret, body, timestamp=int(now.timestamp())),
            EVENT_ID_HEADER: payload["id"],
        }
        return SignedDelivery(headers=headers, body=body)

    # ---------- polling ----------

    def poll_monitor(self, external_id: str) -> SignedDelivery | None:
        """Check one monitor. The first call only records a baseline.

        Returns a delivery when something new turned up, else None. The event id is derived from
        the monitor's stored state and what changed, so a poll that is repeated because its state
        was not saved yields the same id and the webhook route drops the repeat. For a page the
        id also counts the changes reported so far: a page that goes back to earlier content and
        then changes the same way again is a new change with a new id.
        """
        store = self._monitors()
        monitor = store.get(external_id)
        if monitor is None:
            return None
        spec = monitor.spec
        delivery: SignedDelivery | None = None
        if spec.kind == "search":
            # look back two intervals (at least two days) so a late or missed poll loses nothing
            lookback = timedelta(hours=max(48, 2 * spec.schedule_hours))
            since = (self._polling_now() - lookback).date()
            results = self.search_news(spec.target, since=since, limit=20)
            fresh = [r for r in results if r.url not in monitor.seen_urls]
            if monitor.baseline_taken and fresh:
                urls = sorted(r.url for r in fresh)
                digest = hashlib.sha256("\n".join([external_id, *urls]).encode()).hexdigest()
                titles = "; ".join(r.title for r in fresh[:3])
                delivery = self.build_delivery(
                    external_id,
                    monitor.secret,
                    summary=f"{len(fresh)} new result(s) for {spec.name}: {titles}",
                    url=fresh[0].url,
                    event_id=f"evt-{digest[:32]}",
                    data={"matched_urls": urls},
                )
            monitor.seen_urls.update(r.url for r in results)
        else:
            page = self.scrape(spec.target)
            content_hash = hashlib.sha256(page.markdown.encode("utf-8")).hexdigest()
            if monitor.baseline_taken and content_hash != monitor.content_hash:
                transition = [
                    external_id,
                    str(monitor.changes_reported),
                    monitor.content_hash or "",
                    content_hash,
                ]
                digest = hashlib.sha256("\n".join(transition).encode()).hexdigest()
                monitor.changes_reported += 1
                delivery = self.build_delivery(
                    external_id,
                    monitor.secret,
                    summary=f"Page content changed: {page.title or spec.target}",
                    url=page.url,
                    event_id=f"evt-{digest[:32]}",
                )
            monitor.content_hash = content_hash
        monitor.baseline_taken = True
        store[external_id] = monitor  # write back for stores that persist on assignment
        return delivery
