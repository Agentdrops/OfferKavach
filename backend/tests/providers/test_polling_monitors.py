"""`PollingMonitorMixin`: monitors for a provider that has only search and scrape."""

from __future__ import annotations

import pickle
from datetime import UTC, datetime, timedelta

import pytest

from offerkavach.contracts.ports import MonitorSpec, ProviderError
from offerkavach.providers import signing
from offerkavach.providers.fake import FakeProvider

NOW = datetime(2027, 1, 1, 6, 0, tzinfo=UTC)
SEARCH = MonitorSpec(kind="search", target="Acme Widgets", name="News: Acme Widgets")
PAGE = MonitorSpec(kind="page", target="https://acme.example/careers", name="Careers: Acme")


@pytest.fixture
def provider() -> FakeProvider:
    fake = FakeProvider(now=lambda: NOW, with_fixtures=False)
    fake.add_news("Acme Widgets", "Old story", "https://p.example/old", published_at=NOW)
    fake.add_page("https://acme.example/careers", "Careers", "12 roles")
    return fake


def add_story(provider: FakeProvider, slug: str) -> None:
    provider.add_news(
        "Acme Widgets", f"Story {slug}", f"https://p.example/{slug}", published_at=NOW
    )


def test_first_poll_only_records_a_baseline(provider: FakeProvider):
    handle = provider.create_monitor(SEARCH)
    assert provider.poll_monitor(handle.external_id) is None
    assert provider.poll_monitor(handle.external_id) is None  # nothing new since


def test_new_search_results_produce_one_signed_change(provider: FakeProvider):
    handle = provider.create_monitor(SEARCH)
    provider.poll_monitor(handle.external_id)
    add_story(provider, "a")
    add_story(provider, "b")

    delivery = provider.poll_monitor(handle.external_id)

    assert provider.verify_webhook(delivery.headers, delivery.body, handle.webhook_secret)
    change = provider.parse_webhook(delivery.headers, delivery.body)
    assert change.monitor_external_id == handle.external_id
    assert change.summary.startswith("2 new result(s) for News: Acme Widgets")
    assert change.url in {"https://p.example/a", "https://p.example/b"}
    assert change.raw["data"]["matched_urls"] == ["https://p.example/a", "https://p.example/b"]
    assert provider.poll_monitor(handle.external_id) is None  # already reported


def test_old_news_outside_the_lookback_is_not_reported(provider: FakeProvider):
    handle = provider.create_monitor(SEARCH)
    provider.poll_monitor(handle.external_id)
    provider.add_news(
        "Acme Widgets", "Ancient", "https://p.example/ancient", published_at=NOW - timedelta(days=9)
    )
    assert provider.poll_monitor(handle.external_id) is None


def test_the_event_id_depends_only_on_what_changed():
    def run() -> str:
        fake = FakeProvider(now=lambda: NOW, with_fixtures=False)
        handle = fake.create_monitor(SEARCH)
        fake.poll_monitor(handle.external_id)
        add_story(fake, "a")
        delivery = fake.poll_monitor(handle.external_id)
        return fake.parse_webhook(delivery.headers, delivery.body).external_event_id

    assert run() == run()


def test_page_monitor_reports_a_content_change_once(provider: FakeProvider):
    handle = provider.create_monitor(PAGE)
    assert provider.poll_monitor(handle.external_id) is None
    assert provider.poll_monitor(handle.external_id) is None
    provider.add_page("https://acme.example/careers", "Careers", "0 roles")

    delivery = provider.poll_monitor(handle.external_id)

    change = provider.parse_webhook(delivery.headers, delivery.body)
    assert change.summary == "Page content changed: Careers"
    assert change.url == "https://acme.example/careers"
    assert provider.poll_monitor(handle.external_id) is None


def test_a_page_that_flips_back_and_forth_gets_a_new_event_id_each_time(provider: FakeProvider):
    handle = provider.create_monitor(PAGE)
    provider.poll_monitor(handle.external_id)
    ids = []
    for content in ("0 roles", "12 roles", "0 roles"):  # A to B, B to A, then A to B again
        provider.add_page("https://acme.example/careers", "Careers", content)
        delivery = provider.poll_monitor(handle.external_id)
        ids.append(provider.parse_webhook(delivery.headers, delivery.body).external_event_id)
    assert len(set(ids)) == 3


def test_a_page_poll_repeated_from_the_same_saved_state_keeps_its_event_id():
    def run() -> str:
        fake = FakeProvider(now=lambda: NOW, with_fixtures=False)
        fake.add_page("https://acme.example/careers", "Careers", "12 roles")
        handle = fake.create_monitor(PAGE)
        fake.poll_monitor(handle.external_id)
        fake.add_page("https://acme.example/careers", "Careers", "0 roles")
        delivery = fake.poll_monitor(handle.external_id)
        return fake.parse_webhook(delivery.headers, delivery.body).external_event_id

    assert run() == run()


class SavedStore(dict):
    """Stands in for a table: a monitor is saved when assigned and loaded fresh when read."""

    def __setitem__(self, key: str, monitor) -> None:
        super().__setitem__(key, pickle.dumps(monitor))

    def get(self, key: str, default=None):
        return pickle.loads(super().__getitem__(key)) if key in self else default


def test_the_count_of_reported_page_changes_is_saved_with_the_rest_of_the_state():
    store = SavedStore()

    def started() -> FakeProvider:
        """A provider as it is after a restart: nothing in memory, only what the store kept."""
        fake = FakeProvider(now=lambda: NOW, with_fixtures=False)
        fake.monitor_store = store
        return fake

    def change_to(content: str) -> str:
        fake = started()
        fake.add_page("https://acme.example/careers", "Careers", content)
        delivery = fake.poll_monitor(external_id)
        return fake.parse_webhook(delivery.headers, delivery.body).external_event_id

    fake = started()
    fake.add_page("https://acme.example/careers", "Careers", "12 roles")
    external_id = fake.create_monitor(PAGE).external_id
    assert fake.poll_monitor(external_id) is None  # baseline

    first = change_to("0 roles")
    assert pickle.loads(dict.__getitem__(store, external_id)).changes_reported == 1
    back = change_to("12 roles")
    again = change_to("0 roles")  # the same transition as `first`, after two restarts
    assert pickle.loads(dict.__getitem__(store, external_id)).changes_reported == 3
    assert len({first, back, again}) == 3


def test_find_monitors_returns_the_monitors_with_that_name(provider: FakeProvider):
    handle = provider.create_monitor(PAGE)
    provider.create_monitor(SEARCH)
    assert provider.find_monitors(PAGE.name) == [handle]
    assert handle.webhook_secret
    assert provider.find_monitors("Careers") == []


def test_polling_a_deleted_or_unknown_monitor_does_nothing(provider: FakeProvider):
    handle = provider.create_monitor(SEARCH)
    provider.delete_monitor(handle.external_id)
    assert provider.poll_monitor(handle.external_id) is None
    assert provider.poll_monitor("nope") is None


def test_unsupported_monitor_kind_is_refused(provider: FakeProvider):
    with pytest.raises(ProviderError):
        provider.create_monitor(MonitorSpec(kind="feed", target="x", name="n"))  # type: ignore[arg-type]


def test_a_real_adapter_gets_random_ids_and_secrets():
    from offerkavach.providers.polling import PollingMonitorMixin

    class Bare(PollingMonitorMixin):
        name = "bare"

    bare = Bare()
    first, second = bare.create_monitor(SEARCH), bare.create_monitor(SEARCH)
    assert first.external_id != second.external_id
    assert first.webhook_secret != second.webhook_secret
    assert first.external_id.startswith("bare-mon-")


# ---------- signing ----------


def test_signature_check_never_raises_on_odd_input():
    body = b"{}"
    good = signing.sign("s", body, timestamp=1000)
    assert signing.verify(good, body, "s", now=1000)
    for header in (None, "", "t=1000", "v1=abc", "t=1000,v1=\u00e9", "t=\u0661,v1=abc", "a,b"):
        assert signing.verify(header, body, "s", now=1000) is False
    assert signing.verify(good, body, "", now=1000) is False


@pytest.mark.parametrize("digits", [13, 400, 5000])
def test_an_oversized_timestamp_is_an_ordinary_bad_signature(digits: int):
    # 400 digits overflow the float comparison and 5000 cannot be parsed as a number at all
    header = f"t={'9' * digits},v1={'a' * 64}"
    assert signing.verify(header, b"{}", "s", now=1000) is False


def test_any_matching_v1_value_is_accepted():
    body = b"{}"
    good = signing.sign("s", body, timestamp=1000)
    assert signing.verify(good + ",v1=deadbeef", body, "s", now=1000)
    assert signing.verify("v1=deadbeef," + good, body, "s", now=1000)
