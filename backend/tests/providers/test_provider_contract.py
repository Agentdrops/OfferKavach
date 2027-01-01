"""What every `WebIntelProvider` adapter must do, whatever is behind it.

Runs once per entry in `provider_harnesses.HARNESSES`. A new adapter passes these before it is
allowed behind `get_provider()`.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from provider_harnesses import (
    HARNESSES,
    NEWS_QUERY,
    NOW,
    PAGE_MARKDOWN,
    PAGE_URL,
    WEB_QUERY,
    Harness,
    news_url,
)

from offerkavach.contracts.ports import (
    ChangeNotification,
    MonitorHandle,
    MonitorSpec,
    ScrapedPage,
    SearchResult,
    WebIntelProvider,
)

PROVIDERS = sorted(HARNESSES)

SEARCH_SPEC = MonitorSpec(
    kind="search",
    target=NEWS_QUERY,
    name="News: Contract Test Co",
    instructions="Report layoffs.",
    webhook_url="https://api.college.example/api/v1/webhooks/x",
)
PAGE_SPEC = MonitorSpec(
    kind="page",
    target=PAGE_URL,
    name="Careers page: Contract Test Co",
    instructions="Report removed roles.",
    webhook_url="https://api.college.example/api/v1/webhooks/x",
)


@pytest.fixture(params=PROVIDERS)
def harness(request: pytest.FixtureRequest) -> Harness:
    return HARNESSES[request.param]()


def day(age: int):
    return (NOW - timedelta(days=age)).date()


def urls(results: list[SearchResult]) -> set[str]:
    return {r.url for r in results}


def test_satisfies_the_protocol_and_has_a_route_safe_name(harness: Harness):
    provider = harness.provider
    assert isinstance(provider, WebIntelProvider)
    assert provider.name and provider.name == provider.name.lower()
    assert provider.name.isalnum()  # it becomes a URL path segment


# ---------- search ----------


def test_search_news_returns_dated_results(harness: Harness):
    results = harness.provider.search_news(NEWS_QUERY)
    assert urls(results) >= {news_url(40), news_url(20), news_url(5)}
    for result in results:
        assert isinstance(result, SearchResult)
        assert result.title and result.url.startswith("https://")
        assert result.source_name  # evidence is shown with its publisher
        if result.published_at is not None:
            assert result.published_at.tzinfo is not None


def test_search_news_until_drops_later_and_undated_results(harness: Harness):
    results = harness.provider.search_news(NEWS_QUERY, until=day(10))
    assert urls(results) == {news_url(40), news_url(20)}
    assert all(r.published_at is not None for r in results)


def test_search_news_until_includes_that_day(harness: Harness):
    results = harness.provider.search_news(NEWS_QUERY, until=day(20))
    assert urls(results) == {news_url(40), news_url(20)}
    assert urls(harness.provider.search_news(NEWS_QUERY, until=day(21))) == {news_url(40)}


def test_search_news_since_drops_earlier_results(harness: Harness):
    results = harness.provider.search_news(NEWS_QUERY, since=day(30))
    assert {news_url(20), news_url(5)} <= urls(results)
    assert news_url(40) not in urls(results)


def test_search_news_since_and_until_form_a_window(harness: Harness):
    results = harness.provider.search_news(NEWS_QUERY, since=day(30), until=day(10))
    assert urls(results) == {news_url(20)}


def test_search_news_with_an_empty_window_returns_nothing(harness: Harness):
    assert harness.provider.search_news(NEWS_QUERY, since=day(5), until=day(30)) == []


def test_search_news_honours_limit(harness: Harness):
    assert len(harness.provider.search_news(NEWS_QUERY, limit=2)) == 2
    assert harness.provider.search_news(NEWS_QUERY, limit=0) == []


def test_search_web_returns_results_and_honours_limit(harness: Harness):
    results = harness.provider.search_web(WEB_QUERY)
    assert urls(results) >= {f"https://web{n}.example/" for n in range(3)}
    assert all(isinstance(r, SearchResult) and r.title and r.source_name for r in results)
    assert len(harness.provider.search_web(WEB_QUERY, limit=1)) == 1
    assert harness.provider.search_web(WEB_QUERY, limit=0) == []


# ---------- scrape ----------


def test_scrape_returns_markdown_with_a_timezone_aware_fetch_time(harness: Harness):
    page = harness.provider.scrape(PAGE_URL)
    assert isinstance(page, ScrapedPage)
    assert page.url == PAGE_URL
    assert page.title == "Careers"
    assert page.markdown == PAGE_MARKDOWN
    assert page.fetched_at.tzinfo is not None
    assert page.fetched_at <= NOW


# ---------- monitors ----------


@pytest.mark.parametrize("spec", [SEARCH_SPEC, PAGE_SPEC], ids=["search", "page"])
def test_create_monitor_returns_an_id_and_a_secret(harness: Harness, spec: MonitorSpec):
    handle = harness.provider.create_monitor(spec)
    assert isinstance(handle, MonitorHandle)
    assert handle.external_id
    assert handle.webhook_secret


def test_different_monitors_get_different_ids(harness: Harness):
    first = harness.provider.create_monitor(SEARCH_SPEC)
    second = harness.provider.create_monitor(PAGE_SPEC)
    third = harness.provider.create_monitor(replace(SEARCH_SPEC, name="News: Contract Test Co 2"))
    assert len({first.external_id, second.external_id, third.external_id}) == 3


def test_delete_monitor_is_safe_to_repeat(harness: Harness):
    handle = harness.provider.create_monitor(SEARCH_SPEC)
    harness.provider.delete_monitor(handle.external_id)
    harness.provider.delete_monitor(handle.external_id)
    harness.provider.delete_monitor("never-existed")


# ---------- webhooks ----------


def test_a_signed_change_verifies_and_parses(harness: Harness):
    handle = harness.provider.create_monitor(PAGE_SPEC)
    headers, body = harness.change_delivery(handle.external_id, handle.webhook_secret, "evt-1")

    assert harness.provider.verify_webhook(headers, body, handle.webhook_secret) is True
    notification = harness.provider.parse_webhook(headers, body)

    assert isinstance(notification, ChangeNotification)
    assert notification.external_event_id == "evt-1"
    assert notification.monitor_external_id == handle.external_id
    assert "Roles removed" in notification.summary
    assert notification.detected_at is not None and notification.detected_at.tzinfo is not None
    assert notification.raw


def test_the_same_event_keeps_its_id_when_sent_again(harness: Harness):
    first = harness.change_delivery("m1", "s1", "evt-7")
    second = harness.change_delivery("m1", "s1", "evt-7")
    ids = {harness.provider.parse_webhook(h, b).external_event_id for h, b in (first, second)}
    assert ids == {"evt-7"}


def test_header_names_are_matched_without_regard_to_case(harness: Harness):
    headers, body = harness.change_delivery("m1", "s1", "evt-1")
    lowered = {key.lower(): value for key, value in headers.items()}
    assert harness.provider.verify_webhook(lowered, body, "s1") is True


def test_verify_rejects_the_wrong_secret(harness: Harness):
    headers, body = harness.change_delivery("m1", "right-secret", "evt-1")
    assert harness.provider.verify_webhook(headers, body, "wrong-secret") is False
    assert harness.provider.verify_webhook(headers, body, "") is False


def test_verify_rejects_a_changed_body(harness: Harness):
    headers, body = harness.change_delivery("m1", "s1", "evt-1")
    assert harness.provider.verify_webhook(headers, body.replace(b"m1", b"m2"), "s1") is False


def test_verify_rejects_a_missing_or_garbled_signature(harness: Harness):
    headers, body = harness.change_delivery("m1", "s1", "evt-1")
    unsigned = {k: v for k, v in headers.items() if k != harness.signature_header}
    assert harness.provider.verify_webhook(unsigned, body, "s1") is False
    for bad in ("", "garbage", "t=,v1=", "v1=abc", "t=abc,v1=abc"):
        garbled = {**headers, harness.signature_header: bad}
        assert harness.provider.verify_webhook(garbled, body, "s1") is False


def test_a_delivery_that_is_not_a_change_parses_to_none(harness: Harness):
    headers, body = harness.other_delivery("m1", "s1")
    assert harness.provider.verify_webhook(headers, body, "s1") is True
    assert harness.provider.parse_webhook(headers, body) is None
