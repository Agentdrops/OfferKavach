"""The fake provider's built-in data, and the helpers tests and demos rely on."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from offerkavach.config import get_settings
from offerkavach.contracts.ports import MonitorSpec, ProviderError
from offerkavach.providers.contextdev import ContextDevProvider
from offerkavach.providers.factory import get_provider
from offerkavach.providers.fake import FIXTURE_COMPANIES, FakeProvider
from offerkavach.services.rules import source_key

NOW = datetime(2027, 1, 1, 6, 0, tzinfo=UTC)


@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider(now=lambda: NOW)


def test_ships_with_risky_and_calm_companies(fake: FakeProvider):
    assert len(FIXTURE_COMPANIES) == 5
    for company in FIXTURE_COMPANIES:
        assert fake.search_news(company), company
    risky = " ".join(r.title.lower() for r in fake.search_news("Zentrix Labs"))
    assert "lays off" in risky and "onboarding" in risky
    calm = " ".join(r.title.lower() for r in fake.search_news("Harbourline Analytics"))
    assert "hire" in calm and "lay" not in calm


def test_risky_company_news_comes_from_independent_sites(fake: FakeProvider):
    recent = fake.search_news("Zentrix Labs", since=(NOW - timedelta(days=30)).date())
    assert len({source_key(r.url) for r in recent}) >= 3


def test_a_longer_query_that_names_the_company_still_finds_it(fake: FakeProvider):
    query = '"Nimbus Kart" layoffs, hiring freeze, delayed onboarding in India'
    assert {r.title for r in fake.search_news(query)} == {
        r.title for r in fake.search_news("Nimbus Kart")
    }
    assert fake.search_news("nimbus revoked offers")  # first word of the name is enough


def test_an_unknown_company_gets_nothing_rather_than_someone_elses_news(fake: FakeProvider):
    assert fake.search_news("Acme Widgets layoffs hiring freeze") == []
    assert fake.search_news("Labs layoffs") == []


def test_news_is_newest_first_with_undated_last(fake: FakeProvider):
    results = fake.search_news("Nimbus Kart")
    dated = [r.published_at for r in results if r.published_at]
    assert dated == sorted(dated, reverse=True)
    assert results[-1].published_at is None


def test_output_is_the_same_for_the_same_clock():
    first = FakeProvider(now=lambda: NOW).search_news("Veltora Systems")
    second = FakeProvider(now=lambda: NOW).search_news("Veltora Systems")
    assert first == second and first


def test_web_search_finds_careers_pages_and_backup_leads(fake: FakeProvider):
    company = fake.search_web("Harbourline Analytics careers")
    assert company[0].url == "https://harbourline.example/careers"
    leads = fake.search_web("companies hiring freshers software engineer")
    assert leads and all("example" in r.url for r in leads)
    assert not any("Zentrix" in r.title for r in leads)


def test_every_search_result_can_be_read(fake: FakeProvider):
    for company in FIXTURE_COMPANIES:
        for result in fake.search_web(company, limit=50):
            page = fake.scrape(result.url)
            assert page.markdown.strip() and page.fetched_at == NOW


def test_scrape_of_an_unknown_address_says_so(fake: FakeProvider):
    page = fake.scrape("https://nowhere.example/")
    assert "no saved content" in page.markdown


def test_added_results_and_pages_are_served(fake: FakeProvider):
    fake.add_news(
        "Acme Widgets",
        "Acme Widgets shuts its Pune office",
        "https://paper.example/acme",
        snippet="Closure confirmed.",
        source_name="Paper",
        published_at=NOW - timedelta(days=1),
    )
    fake.add_news(None, "Sector-wide hiring slowdown", "https://paper.example/sector")
    [result] = fake.search_news("Acme Widgets")
    assert result.title == "Acme Widgets shuts its Pune office"
    assert "Closure confirmed." in fake.scrape(result.url).markdown
    assert [r.url for r in fake.search_news("hiring slowdown")] == ["https://paper.example/sector"]
    fake.add_page("https://acme.example/careers", "Careers", "No roles.")
    assert fake.scrape("https://acme.example/careers").markdown == "No roles."


def test_monitor_ids_and_secrets_are_stable_across_instances():
    spec = MonitorSpec(kind="search", target="q", name="n", webhook_url="https://x.example/h")
    first = FakeProvider().create_monitor(spec)
    second = FakeProvider().create_monitor(spec)
    assert first == second
    assert first.webhook_secret == FakeProvider.secret_for(first.external_id)


def test_emit_change_signs_with_the_monitors_secret(fake: FakeProvider):
    handle = fake.create_monitor(MonitorSpec(kind="page", target="https://a.example", name="n"))
    assert list(fake.monitors) == [handle.external_id]
    delivery = fake.emit_change(handle.external_id, "Roles removed", url="https://a.example")
    assert fake.verify_webhook(delivery.headers, delivery.body, handle.webhook_secret)
    change = fake.parse_webhook(delivery.headers, delivery.body)
    assert change.summary == "Roles removed" and change.url == "https://a.example"
    assert change.detected_at == NOW
    other = fake.emit_change(handle.external_id, "Roles removed")
    assert (
        fake.parse_webhook(other.headers, other.body).external_event_id != change.external_event_id
    )


def test_malformed_webhook_bodies_raise_a_provider_error(fake: FakeProvider):
    for body in (b"", b"nope", b"[]", b'{"id": "e"}', b'{"type": "change", "id": "e"}'):
        with pytest.raises(ProviderError):
            fake.parse_webhook({}, body)


# ---------- factory ----------


@pytest.fixture
def clean_factory(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("WEB_PROVIDER", raising=False)
    monkeypatch.delenv("CONTEXTDEV_API_KEY", raising=False)
    monkeypatch.chdir("/")  # keep a developer's .env out of the test
    get_settings.cache_clear()
    get_provider.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()
    get_provider.cache_clear()


def test_factory_defaults_to_the_fake(clean_factory):
    provider = get_provider()
    assert isinstance(provider, FakeProvider)
    assert get_provider() is provider


def test_factory_builds_the_contextdev_adapter(clean_factory):
    clean_factory.setenv("WEB_PROVIDER", "contextdev")
    clean_factory.setenv("CONTEXTDEV_API_KEY", "test-key-not-real")
    assert isinstance(get_provider(), ContextDevProvider)


def test_factory_fails_clearly_when_the_key_is_missing(clean_factory):
    clean_factory.setenv("WEB_PROVIDER", "contextdev")
    with pytest.raises(ProviderError, match="CONTEXTDEV_API_KEY"):
        get_provider()
