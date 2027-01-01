"""One harness per adapter for the provider contract tests.

A harness builds the adapter with no network access, loads the same small data set into it, and
knows how to forge the adapter's own webhook deliveries. To put a new adapter under the contract
tests, write `<name>_harness()` here and add it to `HARNESSES`.

The shared data set, relative to `NOW`:

- news for `NEWS_QUERY`: one article 40 days old, one 20 days old, one 5 days old, one undated
- web results for `WEB_QUERY`: three
- a page at `PAGE_URL`
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import respx

from offerkavach.contracts.ports import WebIntelProvider
from offerkavach.providers import signing
from offerkavach.providers.contextdev import ContextDevProvider
from offerkavach.providers.fake import FakeProvider

NOW = datetime(2027, 1, 1, 6, 0, tzinfo=UTC)
NEWS_QUERY = "Contract Test Co layoffs"
WEB_QUERY = "Contract Test Co careers"
PAGE_URL = "https://contracttest.example/careers"
PAGE_MARKDOWN = "# Careers\n\nTwo open roles.\n"
NEWS_AGES: tuple[int | None, ...] = (40, 20, 5, None)

Delivery = tuple[dict[str, str], bytes]


def news_url(age: int | None) -> str:
    return f"https://paper{age if age is not None else 'undated'}.example/story"


def news_time(age: int | None) -> datetime | None:
    return None if age is None else NOW - timedelta(days=age)


def stamp(moment: datetime | None) -> str | None:
    return moment.isoformat().replace("+00:00", "Z") if moment else None


@dataclass
class Harness:
    provider: WebIntelProvider
    # (monitor id, secret, event id) -> headers and body of a signed change delivery
    change_delivery: Callable[[str, str, str], Delivery]
    # (monitor id, secret) -> a signed delivery that is not a change
    other_delivery: Callable[[str, str], Delivery]
    # the header that carries the signature, so tests can remove or alter it
    signature_header: str


def fake_harness() -> Harness:
    provider = FakeProvider(now=lambda: NOW, with_fixtures=False)
    for age in NEWS_AGES:
        provider.add_news(
            "Contract Test Co",
            f"Contract Test Co story {age}",
            news_url(age),
            snippet="Layoffs reported.",
            source_name="Paper",
            published_at=news_time(age),
        )
    for n in range(3):
        provider.add_web_result(
            "Contract Test Co", f"Result {n}", f"https://web{n}.example/", snippet="Careers"
        )
    provider.add_page(PAGE_URL, "Careers", PAGE_MARKDOWN)

    def change(monitor_id: str, secret: str, event_id: str) -> Delivery:
        d = provider.emit_change(monitor_id, "Roles removed", event_id=event_id, secret=secret)
        return d.headers, d.body

    def other(monitor_id: str, secret: str) -> Delivery:
        d = provider.emit_heartbeat(monitor_id, secret=secret)
        return d.headers, d.body

    return Harness(provider, change, other, "X-Webhook-Signature")


CONTEXTDEV_BASE = "https://api.contextdev.test"


def contextdev_router() -> respx.MockRouter:
    """A stand-in for the Context.dev API, shaped like its documented responses.

    Its news search deliberately ignores the date filter and the limit, so the contract tests
    prove the adapter filters for itself.
    """
    router = respx.MockRouter(base_url=f"{CONTEXTDEV_BASE}/v1", assert_all_called=False)
    articles = [
        {
            "id": f"art_{age}",
            "story_id": f"story_{age}",
            "url": news_url(age),
            "title": f"Contract Test Co story {age}",
            "description": "Layoffs reported.",
            "language": "en",
            "authors": [],
            "image_url": None,
            "published_at": stamp(news_time(age)),
            "type": "editorial",
            "source": {"name": "Paper", "domain": "paper.example", "direct": True},
            "match": None,
        }
        for age in NEWS_AGES
    ]
    router.post("/news/search").respond(
        200,
        json={
            "data": articles,
            "has_more": False,
            "next_cursor": None,
            "meta": {"count": len(articles)},
            "request_id": "00000000-0000-0000-0000-000000000001",
        },
    )
    router.post("/search").respond(
        200,
        json={
            "results": [
                {
                    "url": f"https://web{n}.example/",
                    "title": f"Result {n}",
                    "description": "Careers",
                    "published_at": None,
                    "entities": [],
                }
                for n in range(3)
            ],
            "next_cursor": None,
            "request_id": "00000000-0000-0000-0000-000000000002",
        },
    )
    router.post("/web/scrape").respond(
        200,
        json={
            "url": PAGE_URL,
            "markdown": {"requested": True, "success": True, "data": PAGE_MARKDOWN},
            "metadata": {"title": "Careers"},
            "cache_metadata": {"status": "miss", "age_ms": 0},
            "request_id": "00000000-0000-0000-0000-000000000003",
        },
    )
    created: dict[str, dict] = {}
    serial = 0

    def create(request: httpx.Request) -> httpx.Response:
        nonlocal serial
        sent = json.loads(request.content)
        serial += 1
        monitor_id = f"mon_{serial:03d}"
        webhook = None
        if sent.get("webhook"):
            webhook = {**sent["webhook"], "secret": f"whsec_{monitor_id}"}
        created[monitor_id] = {
            "id": monitor_id,
            "name": sent["name"],
            "tags": sent.get("tags", []),
            "status": "active",
            "webhook": webhook,
        }
        return httpx.Response(201, json={**created[monitor_id], "initial_run_id": "r"})

    def delete(request: httpx.Request, monitor_id: str) -> httpx.Response:
        if created.pop(monitor_id, None) is not None:
            return httpx.Response(200, json={"id": monitor_id, "deleted": True})
        return httpx.Response(404, json={"error_code": "NOT_FOUND", "message": "No monitor"})

    def listing(request: httpx.Request) -> httpx.Response:
        tags = set(request.url.params.get("tags", "").split(","))
        data = [m for m in reversed(created.values()) if tags & set(m["tags"])]
        return httpx.Response(200, json={"data": data, "has_more": False, "next_cursor": None})

    router.post("/monitors").mock(side_effect=create)
    router.get("/monitors").mock(side_effect=listing)
    router.delete(path__regex=r"/monitors/(?P<monitor_id>[^/]+)$").mock(side_effect=delete)
    return router


def contextdev_provider(router: respx.MockRouter, **kwargs) -> ContextDevProvider:
    options = {"now": lambda: NOW, "sleep": lambda seconds: None, **kwargs}
    return ContextDevProvider(
        api_key="test-key-not-real",
        base_url=CONTEXTDEV_BASE,
        client=httpx.Client(transport=httpx.MockTransport(router.handler)),
        **options,
    )


def contextdev_delivery(secret: str, payload: dict, *, timestamp: int | None = None) -> Delivery:
    body = json.dumps(payload).encode()
    stamp = int(NOW.timestamp()) if timestamp is None else timestamp
    headers = {
        "Content-Type": "application/json",
        "X-Context-Event": payload["event"],
        "X-Context-Id": payload["id"],
        "X-Context-Signature": signing.sign(secret, body, timestamp=stamp),
    }
    return headers, body


def contextdev_change_payload(monitor_id: str, event_id: str) -> dict:
    """The `change.detected` example from the Context.dev webhook docs, with ids swapped in."""
    return {
        "id": event_id,
        "event": "change.detected",
        "created_at": "2027-01-01T05:59:58.000Z",
        "data": {
            "change": {
                "id": "chg_01JA2B3C",
                "mode": "web",
                "monitor_id": monitor_id,
                "run_id": "run_01JA2B30",
                "target_type": "page",
                "change_detection_type": "semantic",
                "title": "Roles removed",
                "summary": "The careers page no longer lists graduate roles.",
                "detected_at": "2027-01-01T05:59:50.000Z",
                "url": PAGE_URL,
                "importance": "high",
                "confidence": 0.94,
                "evidence": [{"url": PAGE_URL, "before": "12 roles", "after": "0 roles"}],
                "tags": [],
            }
        },
    }


def contextdev_run_payload(monitor_id: str) -> dict:
    return {
        "id": "evt_run_1",
        "event": "run.completed",
        "created_at": "2027-01-01T05:59:58.000Z",
        "data": {
            "run": {
                "id": "run_01JA2B30",
                "status": "completed",
                "monitor_id": monitor_id,
                "run_type": "scheduled",
                "change_detected": False,
                "change_id": None,
                "baseline_created": False,
            },
            "change": None,
        },
    }


def contextdev_harness() -> Harness:
    provider = contextdev_provider(contextdev_router())

    def change(monitor_id: str, secret: str, event_id: str) -> Delivery:
        return contextdev_delivery(secret, contextdev_change_payload(monitor_id, event_id))

    def other(monitor_id: str, secret: str) -> Delivery:
        return contextdev_delivery(secret, contextdev_run_payload(monitor_id))

    return Harness(provider, change, other, "X-Context-Signature")


HARNESSES: dict[str, Callable[[], Harness]] = {
    "fake": fake_harness,
    "contextdev": contextdev_harness,
}
