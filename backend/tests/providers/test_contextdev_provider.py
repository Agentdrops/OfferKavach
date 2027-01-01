"""Context.dev adapter: the requests it sends, and how it handles failure. No network."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx
from provider_harnesses import (
    CONTEXTDEV_BASE,
    NOW,
    PAGE_URL,
    contextdev_change_payload,
    contextdev_delivery,
    contextdev_provider,
    contextdev_router,
    stamp,
)

from offerkavach.contracts.ports import MonitorSpec, ProviderError
from offerkavach.providers.common import IST
from offerkavach.providers.contextdev import ContextDevProvider, _name_tag

V1 = f"{CONTEXTDEV_BASE}/v1"


def empty_router() -> respx.MockRouter:
    return respx.MockRouter(base_url=V1, assert_all_called=False)


def sent(route: respx.Route, index: int = -1) -> dict:
    return json.loads(route.calls[index].request.content)


def article(url: str, published_at: datetime | None) -> dict:
    return {
        "url": url,
        "title": "T",
        "description": "D",
        "published_at": stamp(published_at),
        "source": {"name": "", "domain": "paper.example"},
    }


def test_refuses_to_start_without_an_api_key():
    with pytest.raises(ProviderError):
        ContextDevProvider(api_key="")


# ---------- requests ----------


def test_news_search_sends_the_documented_body_and_auth():
    router = contextdev_router()
    provider = contextdev_provider(router)
    provider.search_news("Acme layoffs", since=date(2026, 12, 1), until=date(2026, 12, 15), limit=7)

    request = router.routes[0].calls.last.request
    assert request.url == f"{V1}/news/search"
    assert request.headers["authorization"] == "Bearer test-key-not-real"
    body = json.loads(request.content)
    assert body["searchBy"] == {"type": "natural_language", "query": "Acme layoffs"}
    assert body["limit"] == 7
    start = datetime(2026, 12, 1, tzinfo=IST)
    end = datetime(2026, 12, 16, tzinfo=IST)
    assert body["filterBy"] == {
        "date": {"from": int(start.timestamp() * 1000), "to": int(end.timestamp() * 1000) - 1}
    }


def test_news_search_without_dates_sends_no_filter_and_caps_the_page_size():
    router = contextdev_router()
    contextdev_provider(router).search_news("Acme", limit=500)
    body = sent(router.routes[0])
    assert "filterBy" not in body
    assert body["limit"] == 100


def test_news_search_does_not_call_the_api_for_an_impossible_window():
    router = contextdev_router()
    provider = contextdev_provider(router)
    assert provider.search_news("Acme", since=date(2026, 12, 2), until=date(2026, 12, 1)) == []
    assert router.routes[0].call_count == 0


def test_news_dates_are_judged_as_india_calendar_days():
    # 19:00 UTC on 10 Dec is 00:30 on 11 Dec in India: too late for until=10 Dec
    router = empty_router()
    router.post("/news/search").respond(
        200,
        json={
            "data": [
                article("https://a.example/late", datetime(2026, 12, 10, 19, 0, tzinfo=UTC)),
                article("https://a.example/ok", datetime(2026, 12, 10, 18, 0, tzinfo=UTC)),
            ],
            "has_more": False,
            "next_cursor": None,
        },
    )
    results = contextdev_provider(router).search_news("Acme", until=date(2026, 12, 10))
    assert [r.url for r in results] == ["https://a.example/ok"]
    assert results[0].source_name == "paper.example"  # falls back to the domain


def test_news_search_follows_the_cursor_until_it_has_enough():
    router = empty_router()
    pages = [
        {
            "data": [article("https://a.example/1", NOW), article("https://a.example/1", NOW)],
            "has_more": True,
            "next_cursor": "c2",
        },
        {"data": [article("https://a.example/2", NOW)], "has_more": False, "next_cursor": None},
    ]
    route = router.post("/news/search").mock(
        side_effect=[httpx.Response(200, json=page) for page in pages]
    )
    results = contextdev_provider(router).search_news("Acme", limit=5)
    assert [r.url for r in results] == ["https://a.example/1", "https://a.example/2"]
    assert "cursor" not in sent(route, 0) and sent(route, 1)["cursor"] == "c2"


def test_web_search_sends_the_web_index():
    router = contextdev_router()
    results = contextdev_provider(router).search_web("Acme careers", limit=3)
    assert sent(router.routes[1]) == {"query": "Acme careers", "index": {"id": "web"}, "limit": 3}
    assert results[0].source_name == "web0.example"


def test_scrape_asks_for_markdown_and_subtracts_cache_age():
    router = empty_router()
    route = router.post("/web/scrape").respond(
        200,
        json={
            "url": "https://acme.example/jobs",
            "markdown": {"requested": True, "success": True, "data": "# Jobs"},
            "metadata": {"title": "Jobs"},
            "cache_metadata": {"status": "hit", "age_ms": 120_000},
        },
    )
    page = contextdev_provider(router).scrape("https://acme.example/careers")
    body = sent(route)
    assert body["url"] == "https://acme.example/careers"
    assert body["formats"] == {"markdown": True}
    assert page.url == "https://acme.example/jobs"  # the final address after redirects
    assert page.fetched_at == NOW - timedelta(minutes=2)


def test_scrape_raises_when_the_markdown_output_failed_inside_a_200():
    for code, retryable in (("WEBSITE_BLOCKED", False), ("REQUEST_TIMEOUT", True)):
        router = empty_router()
        router.post("/web/scrape").respond(
            200,
            json={
                "url": PAGE_URL,
                "markdown": {
                    "requested": True,
                    "success": False,
                    "data": None,
                    "error_code": code,
                    "message": "nope",
                },
            },
        )
        with pytest.raises(ProviderError) as caught:
            contextdev_provider(router).scrape(PAGE_URL)
        assert caught.value.retryable is retryable
        assert code in str(caught.value)


def test_create_search_monitor_sends_query_instructions_schedule_and_webhook():
    router = contextdev_router()
    handle = contextdev_provider(router).create_monitor(
        MonitorSpec(
            kind="search",
            target='"Acme" layoffs',
            name="News: Acme",
            instructions="Report layoffs.",
            webhook_url="https://api.college.example/api/v1/webhooks/contextdev",
            schedule_hours=12,
        )
    )
    create_route = next(r for r in router.routes if r.call_count)
    assert sent(create_route) == {
        "name": "News: Acme",
        "tags": [_name_tag("News: Acme")],
        "target": {"type": "search", "query": '"Acme" layoffs', "instructions": "Report layoffs."},
        "schedule": {"type": "interval", "frequency": 12, "unit": "hours"},
        "webhook": {
            "url": "https://api.college.example/api/v1/webhooks/contextdev",
            "events": ["change.detected"],
            "retry": {},
        },
    }
    assert handle.external_id == "mon_001"
    assert handle.webhook_secret == "whsec_mon_001"


def test_create_page_and_sitemap_monitors_use_url_targets():
    router = contextdev_router()
    provider = contextdev_provider(router)
    create_route = router.routes[3]
    page = MonitorSpec(kind="page", target=PAGE_URL, name="P", instructions="Roles removed.")
    handle = provider.create_monitor(page)
    assert sent(create_route)["target"] == {
        "type": "page",
        "url": PAGE_URL,
        "instructions": "Roles removed.",
    }
    assert "webhook" not in sent(create_route)
    assert handle.webhook_secret is None  # no webhook asked for, so no secret

    sitemap = MonitorSpec(kind="sitemap", target="https://acme.example/sitemap.xml", name="S")
    provider.create_monitor(sitemap)
    assert sent(create_route)["target"] == {
        "type": "sitemap",
        "url": "https://acme.example/sitemap.xml",
    }


def test_delete_monitor_escapes_the_id():
    router = empty_router()
    route = router.delete(path__regex=r"/monitors/.+").respond(200, json={"deleted": True})
    contextdev_provider(router).delete_monitor("mon/../x")
    assert route.calls.last.request.url.raw_path.endswith(b"/monitors/mon%2F..%2Fx")


# ---------- failures and retries ----------


def test_retries_a_rate_limit_and_waits_as_told():
    router = empty_router()
    route = router.post("/search").mock(
        side_effect=[
            httpx.Response(
                429,
                headers={"Retry-After": "3"},
                json={"error_code": "RATE_LIMITED", "message": "slow down"},
            ),
            httpx.Response(200, json={"results": [], "next_cursor": None}),
        ]
    )
    waits: list[float] = []
    provider = contextdev_provider(router, sleep=waits.append)
    assert provider.search_web("Acme") == []
    assert route.call_count == 2
    assert waits == [3.0]


def test_a_very_long_retry_after_is_capped():
    router = empty_router()
    router.post("/search").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "86400"}, json={}),
            httpx.Response(200, json={"results": []}),
        ]
    )
    waits: list[float] = []
    contextdev_provider(router, sleep=waits.append).search_web("Acme")
    assert waits == [30.0]


@pytest.mark.parametrize("status", [500, 502, 503, 504, 408, 429])
def test_gives_up_after_bounded_retries_with_a_retryable_error(status: int):
    router = empty_router()
    route = router.post("/search").respond(status, json={"error_code": "X", "message": "boom"})
    waits: list[float] = []
    provider = contextdev_provider(router, sleep=waits.append, max_retries=2)
    with pytest.raises(ProviderError) as caught:
        provider.search_web("Acme")
    assert caught.value.retryable is True
    assert route.call_count == 3
    assert len(waits) == 2 and waits[0] < waits[1]  # backoff grows


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "INPUT_VALIDATION_ERROR"),
        (401, "UNAUTHORIZED"),
        (402, "USAGE_EXCEEDED"),
        (403, "MONITOR_LIMIT_EXCEEDED"),
        (404, "NOT_FOUND"),
    ],
)
def test_client_errors_are_not_retried_and_not_retryable(status: int, code: str):
    router = empty_router()
    route = router.post("/search").respond(status, json={"error_code": code, "message": "no"})
    with pytest.raises(ProviderError) as caught:
        contextdev_provider(router).search_web("Acme")
    assert caught.value.retryable is False
    assert route.call_count == 1
    assert code in str(caught.value) and str(status) in str(caught.value)
    assert "test-key-not-real" not in str(caught.value)


@pytest.mark.parametrize("status", [501, 505])
def test_server_errors_that_cannot_succeed_later_are_not_retried(status: int):
    # the provider's error guide lists 500, 502, 503 and the timeouts as worth retrying; 501 and
    # 505 mean the request itself is not supported
    router = empty_router()
    route = router.post("/search").respond(status, json={"message": "no"})
    with pytest.raises(ProviderError) as caught:
        contextdev_provider(router).search_web("Acme")
    assert caught.value.retryable is False
    assert route.call_count == 1


def test_validation_errors_with_a_list_message_are_readable():
    router = empty_router()
    issues = [{"code": "too_big", "path": ["limit"], "message": "Too big"}]
    router.post("/search").respond(400, json={"error_code": "BAD", "message": issues})
    with pytest.raises(ProviderError, match="Too big"):
        contextdev_provider(router).search_web("Acme")


def test_timeouts_and_connection_failures_are_retried_then_retryable():
    for error in (httpx.ReadTimeout("slow"), httpx.ConnectError("down")):
        router = empty_router()
        route = router.post("/search").mock(side_effect=error)
        with pytest.raises(ProviderError) as caught:
            contextdev_provider(router, max_retries=1).search_web("Acme")
        assert caught.value.retryable is True
        assert route.call_count == 2


def test_a_timeout_then_success_returns_the_result():
    router = empty_router()
    router.post("/search").mock(
        side_effect=[httpx.ReadTimeout("slow"), httpx.Response(200, json={"results": []})]
    )
    assert contextdev_provider(router).search_web("Acme") == []


def test_non_json_success_is_a_retryable_error():
    router = empty_router()
    router.post("/search").respond(200, text="<html>gateway</html>")
    with pytest.raises(ProviderError) as caught:
        contextdev_provider(router).search_web("Acme")
    assert caught.value.retryable is True


SPEC = MonitorSpec(kind="search", target="Acme", name="News: Acme")


@pytest.mark.parametrize("failure", [httpx.Response(500, json={}), httpx.ReadTimeout("slow")])
def test_create_monitor_is_not_repeated_when_the_outcome_is_unknown(failure):
    # there is no idempotency key, so a blind repeat could leave two monitors
    router = empty_router()
    route = router.post("/monitors").mock(side_effect=[failure, httpx.Response(201, json={})])
    with pytest.raises(ProviderError) as caught:
        contextdev_provider(router).create_monitor(SPEC)
    assert caught.value.retryable is True
    assert route.call_count == 1


@pytest.mark.parametrize("failure", [httpx.Response(429, json={}), httpx.ConnectError("down")])
def test_create_monitor_is_repeated_when_the_request_never_ran(failure):
    router = empty_router()
    route = router.post("/monitors").mock(
        side_effect=[failure, httpx.Response(201, json={"id": "mon_9", "webhook": None})]
    )
    assert contextdev_provider(router).create_monitor(SPEC).external_id == "mon_9"
    assert route.call_count == 2


def test_create_monitor_without_an_id_in_the_response_fails():
    router = empty_router()
    router.post("/monitors").respond(201, json={"status": "active"})
    with pytest.raises(ProviderError):
        contextdev_provider(router).create_monitor(SPEC)


HOOKED = MonitorSpec(
    kind="search", target="Acme", name="News: Acme", webhook_url="https://api.college.example/h"
)


@pytest.mark.parametrize("webhook", [None, {}, {"url": "https://x.example", "secret": ""}])
def test_a_webhook_monitor_created_without_a_secret_is_deleted_and_refused(webhook):
    router = empty_router()
    router.post("/monitors").respond(201, json={"id": "mon_7", "webhook": webhook})
    removed = router.delete("/monitors/mon_7").respond(200, json={"deleted": True})
    with pytest.raises(ProviderError, match="no webhook secret") as caught:
        contextdev_provider(router).create_monitor(HOOKED)
    assert removed.call_count == 1  # not left running where nothing can verify its deliveries
    assert "deleted again" in str(caught.value)


def test_a_secretless_monitor_that_cannot_be_deleted_is_named_in_the_error():
    router = empty_router()
    router.post("/monitors").respond(201, json={"id": "mon_7", "webhook": None})
    router.delete("/monitors/mon_7").respond(403, json={"error_code": "FORBIDDEN"})
    with pytest.raises(ProviderError, match="mon_7 could not be deleted"):
        contextdev_provider(router).create_monitor(HOOKED)


@pytest.mark.parametrize(("status", "retryable"), [(503, True), (429, True), (403, False)])
def test_a_failed_cleanup_of_a_secretless_monitor_keeps_its_retryability(status, retryable):
    router = empty_router()
    router.post("/monitors").respond(201, json={"id": "mon_7", "webhook": None})
    router.delete("/monitors/mon_7").respond(status, json={"error_code": "X"})
    with pytest.raises(ProviderError, match="mon_7 could not be deleted") as caught:
        contextdev_provider(router).create_monitor(HOOKED)
    # Retryable means the sync runs again, finds the leftover by name and deletes it.
    assert caught.value.retryable is retryable


def test_a_secretless_monitor_that_was_deleted_is_a_permanent_error():
    router = empty_router()
    router.post("/monitors").respond(201, json={"id": "mon_7", "webhook": None})
    router.delete("/monitors/mon_7").respond(200, json={"deleted": True})
    with pytest.raises(ProviderError) as caught:
        contextdev_provider(router).create_monitor(HOOKED)
    assert caught.value.retryable is False  # the key cannot see secrets; trying again is no use


def monitor_page(number: int, *, last: bool) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "data": [{"id": f"mon_{number}", "name": "News: Acme", "webhook": {"secret": "s"}}],
            "has_more": not last,
            "next_cursor": None if last else f"c{number + 1}",
        },
    )


def monitor_pages_by_cursor(pages: int):
    """Serves page n only to the request that carries page n's cursor (none for the first).

    A request that drops the cursor gets page 1 again, and one with a cursor that was never
    handed out gets a 400, as the real API would answer; neither gets "the next page".
    """

    def respond(request: httpx.Request) -> httpx.Response:
        cursor = request.url.params.get("cursor")
        number = (
            1 if cursor is None else int(cursor.removeprefix("c")) if cursor[1:].isdigit() else 0
        )
        if not 1 <= number <= pages or (cursor is not None and number == 1):
            return httpx.Response(
                400, json={"error": {"code": "INVALID_CURSOR", "message": cursor}}
            )
        return monitor_page(number, last=number == pages)

    return respond


def test_find_monitors_reads_every_page_however_many_there_are():
    router = empty_router()
    pages = 12  # more than the five pages an earlier version stopped at without saying so
    route = router.get("/monitors").mock(side_effect=monitor_pages_by_cursor(pages))
    found = contextdev_provider(router).find_monitors("News: Acme")
    assert [h.external_id for h in found] == [f"mon_{n}" for n in range(1, pages + 1)]
    requests = [dict(call.request.url.params) for call in route.calls]
    same = {"tags": _name_tag("News: Acme"), "limit": "100"}
    assert requests == [same] + [{**same, "cursor": f"c{n}"} for n in range(2, pages + 1)]


def test_the_page_mock_does_not_serve_a_request_with_the_wrong_cursor():
    respond = monitor_pages_by_cursor(3)

    def ask(query: str) -> httpx.Response:
        return respond(httpx.Request("GET", f"{V1}/monitors{query}"))

    assert ask("").json()["data"][0]["id"] == "mon_1"  # a dropped cursor starts again
    assert ask("?cursor=c3").json()["data"][0]["id"] == "mon_3"
    for wrong in ("?cursor=c1", "?cursor=c4", "?cursor=zz", "?cursor="):
        assert ask(wrong).status_code == 400


def test_find_monitors_fails_instead_of_returning_part_of_an_endless_list():
    router = empty_router()
    numbers = iter(range(1, 10_000))
    route = router.get("/monitors").mock(
        side_effect=lambda request: monitor_page(next(numbers), last=False)
    )
    with pytest.raises(ProviderError, match="did not end") as caught:
        contextdev_provider(router).find_monitors("News: Acme")
    assert route.call_count == 50
    # Every page was a good answer; reading the same fifty again would end the same way.
    assert caught.value.retryable is False


@pytest.mark.parametrize("cursor", [None, "", "c1"])
def test_find_monitors_fails_when_more_is_promised_without_a_new_cursor(cursor):
    router = empty_router()
    first = {"data": [], "has_more": True, "next_cursor": "c1"}
    stuck = {"data": [], "has_more": True, "next_cursor": cursor}
    router.get("/monitors").mock(
        side_effect=[httpx.Response(200, json=first), httpx.Response(200, json=stuck)]
    )
    with pytest.raises(ProviderError, match="cursor") as caught:
        contextdev_provider(router).find_monitors("News: Acme")
    # One bad page: the job's next delivery reads the listing again from the start.
    assert caught.value.retryable is True


def test_find_monitors_lists_by_tag_and_keeps_exact_name_matches():
    router = contextdev_router()
    provider = contextdev_provider(router)
    first = provider.create_monitor(HOOKED)
    provider.create_monitor(MonitorSpec(kind="search", target="Other", name="News: Other"))
    second = provider.create_monitor(HOOKED)

    found = provider.find_monitors("News: Acme")

    assert [h.external_id for h in found] == [second.external_id, first.external_id]
    assert found[0].webhook_secret == second.webhook_secret
    listing = next(r for r in router.routes if r.calls and r.calls.last.request.method == "GET")
    assert dict(listing.calls.last.request.url.params) == {
        "tags": _name_tag("News: Acme"),
        "limit": "100",
    }
    assert provider.find_monitors("News: Nobody") == []


def test_find_monitors_follows_the_cursor_and_ignores_other_names_and_missing_secrets():
    router = empty_router()
    pages = [
        {
            "data": [{"id": "mon_1", "name": "News: Acme", "webhook": {"url": "https://x"}}],
            "has_more": True,
            "next_cursor": "c2",
        },
        {
            "data": [
                {"id": "mon_2", "name": "News: Acme Two", "webhook": {"secret": "whsec_2"}},
                {"id": "mon_3", "name": "News: Acme", "webhook": {"secret": "whsec_3"}},
                "junk",
            ],
            "has_more": False,
            "next_cursor": None,
        },
    ]
    route = router.get("/monitors").mock(
        side_effect=[httpx.Response(200, json=page) for page in pages]
    )
    found = contextdev_provider(router).find_monitors("News: Acme")
    assert [(h.external_id, h.webhook_secret) for h in found] == [
        ("mon_1", None),
        ("mon_3", "whsec_3"),
    ]
    assert route.calls.last.request.url.params["cursor"] == "c2"


def test_delete_monitor_reports_real_failures():
    router = empty_router()
    router.delete(path__regex=r"/monitors/.+").respond(403, json={"error_code": "FORBIDDEN"})
    with pytest.raises(ProviderError) as caught:
        contextdev_provider(router).delete_monitor("mon_1")
    assert caught.value.retryable is False


# ---------- webhooks ----------


def test_verifies_a_signature_computed_the_documented_way():
    import hashlib
    import hmac

    body = b'{"id":"evt_1","event":"change.detected"}'
    secret = "whsec_example"
    t = str(int(NOW.timestamp()))
    v1 = hmac.new(secret.encode(), t.encode() + b"." + body, hashlib.sha256).hexdigest()
    provider = contextdev_provider(empty_router())
    assert provider.verify_webhook({"X-Context-Signature": f"t={t},v1={v1}"}, body, secret)
    assert not provider.verify_webhook({"X-Context-Signature": f"t={t},v1={v1[:-1]}0"}, body, "x")


@pytest.mark.parametrize("offset", [-301, 301])
def test_rejects_a_signature_outside_the_five_minute_window(offset: int):
    payload = contextdev_change_payload("mon_1", "evt_1")
    stale = int(NOW.timestamp()) + offset
    headers, body = contextdev_delivery("s", payload, timestamp=stale)
    assert contextdev_provider(empty_router()).verify_webhook(headers, body, "s") is False


@pytest.mark.parametrize("offset", [-299, 299])
def test_accepts_a_signature_inside_the_window(offset: int):
    payload = contextdev_change_payload("mon_1", "evt_1")
    headers, body = contextdev_delivery("s", payload, timestamp=int(NOW.timestamp()) + offset)
    assert contextdev_provider(empty_router()).verify_webhook(headers, body, "s") is True


def test_parses_the_documented_change_payload():
    headers, body = contextdev_delivery("s", contextdev_change_payload("mon_1", "evt_1"))
    change = contextdev_provider(empty_router()).parse_webhook(headers, body)
    assert change.external_event_id == "evt_1"
    assert change.monitor_external_id == "mon_1"
    assert change.summary == "Roles removed: The careers page no longer lists graduate roles."
    assert change.url == PAGE_URL
    assert change.detected_at == datetime(2027, 1, 1, 5, 59, 50, tzinfo=UTC)
    assert change.raw["data"]["change"]["confidence"] == 0.94


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not json",
        b"[]",
        b'{"id": "evt_1"}',
        b'{"id": "evt_1", "event": "change.detected", "data": {}}',
        b'{"id": "", "event": "change.detected", "data": {"change": {"monitor_id": "m"}}}',
        b'{"id": "evt_1", "event": "change.detected", "data": {"change": {}}}',
    ],
)
def test_malformed_webhook_bodies_raise_a_provider_error(body: bytes):
    with pytest.raises(ProviderError) as caught:
        contextdev_provider(empty_router()).parse_webhook({}, body)
    assert caught.value.retryable is False


def test_an_event_id_header_that_disagrees_with_the_body_is_refused():
    headers, body = contextdev_delivery("s", contextdev_change_payload("mon_1", "evt_1"))
    with pytest.raises(ProviderError):
        contextdev_provider(empty_router()).parse_webhook(
            {**headers, "X-Context-Id": "evt_2"}, body
        )
