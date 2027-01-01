from datetime import UTC, date, datetime

from conftest import StubNews, article

from offerkavach.backtest.cache import CachedNews

Q = '"Example Grocer" layoffs India'
ARTICLES = [
    article("2025-01-05", "Example Grocer lays off 300", "https://a.example/1", "snip"),
    article(None, "Example Grocer undated", "https://a.example/2"),
]
RANGE = {"since": date(2025, 1, 1), "until": date(2025, 1, 8)}


def test_second_identical_search_is_served_from_disk(tmp_path):
    inner = StubNews(ARTICLES, honour_until=False)
    cached = CachedNews(inner, tmp_path / "cache", provider_name="stub")
    assert not cached.is_cached(Q, **RANGE)
    first = cached.search_news(Q, **RANGE)
    assert cached.is_cached(Q, **RANGE)
    second = cached.search_news(Q, **RANGE)
    assert first == second == ARTICLES  # dates, including a missing one, survive the round trip
    assert first[0].published_at == datetime(2025, 1, 5, tzinfo=UTC)
    assert len(inner.calls) == 1 and cached.calls == 1 and cached.hits == 1

    # a new process with the same directory makes no call at all
    fresh_inner = StubNews([])
    fresh = CachedNews(fresh_inner, tmp_path / "cache", provider_name="stub")
    assert fresh.search_news(Q, **RANGE) == ARTICLES
    assert fresh_inner.calls == []


def test_key_includes_query_dates_limit_and_provider(tmp_path):
    inner = StubNews(ARTICLES, honour_until=False)
    cached = CachedNews(inner, tmp_path, provider_name="stub")
    cached.search_news(Q, **RANGE)
    cached.search_news(Q.replace("layoffs", "shutdown"), **RANGE)
    cached.search_news(Q, since=RANGE["since"], until=date(2025, 1, 15))
    cached.search_news(Q, since=date(2024, 12, 1), until=RANGE["until"])
    cached.search_news(Q, limit=5, **RANGE)
    assert len(inner.calls) == 5 and cached.hits == 0

    other = CachedNews(inner, tmp_path, provider_name="other")
    assert not other.is_cached(Q, **RANGE)


def test_empty_results_are_cached_too(tmp_path):
    inner = StubNews([])
    cached = CachedNews(inner, tmp_path, provider_name="stub")
    assert cached.search_news(Q, **RANGE) == []
    assert cached.search_news(Q, **RANGE) == []
    assert len(inner.calls) == 1


def test_bypass_neither_reads_nor_writes(tmp_path):
    inner = StubNews(ARTICLES, honour_until=False)
    CachedNews(inner, tmp_path, provider_name="stub").search_news(Q, **RANGE)
    files_before = sorted(p.name for p in tmp_path.iterdir())

    bypass = CachedNews(inner, tmp_path, provider_name="stub", enabled=False)
    assert not bypass.is_cached(Q, **RANGE)
    bypass.search_news(Q, **RANGE)
    bypass.search_news(Q.replace("layoffs", "shutdown"), **RANGE)
    assert len(inner.calls) == 3 and bypass.hits == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == files_before


def test_cache_directory_ignores_itself_in_git_and_survives_a_corrupt_entry(tmp_path):
    inner = StubNews(ARTICLES, honour_until=False)
    cached = CachedNews(inner, tmp_path, provider_name="stub")
    cached.search_news(Q, **RANGE)
    assert (tmp_path / ".gitignore").read_text() == "*\n"
    entry = next(p for p in tmp_path.iterdir() if p.suffix == ".json")
    entry.write_text("{not json", encoding="utf-8")
    assert cached.search_news(Q, **RANGE) == ARTICLES
    assert len(inner.calls) == 2
    assert cached.search_news(Q, **RANGE) == ARTICLES and len(inner.calls) == 2


def test_an_entry_the_search_would_reject_is_not_counted_as_cached(tmp_path):
    inner = StubNews(ARTICLES, honour_until=False)
    cached = CachedNews(inner, tmp_path, provider_name="stub")
    cached.search_news(Q, **RANGE)
    entry = next(p for p in tmp_path.iterdir() if p.suffix == ".json")
    assert cached.is_cached(Q, **RANGE)
    good = entry.read_text(encoding="utf-8")

    for broken in (
        "{not json",
        "[]",
        "{}",
        '{"results": null}',
        '{"results": [null]}',
        '{"results": ["text"]}',
        '{"results": [{"title": "no url"}]}',
        '{"results": {}}',  # can be iterated, but is not a list of results
        '{"results": ""}',
        '{"results": "text"}',
        '"results"',
        '{"results": [{"title": "t", "url": "https://n.example/a", "snippet": 5}]}',
        '{"results": [{"title": "t", "url": "https://n.example/a", "snippet": null}]}',
        '{"results": [{"title": "t", "url": "https://n.example/a", "source_name": ["x"]}]}',
        '{"results": [{"title": "t", "url": "https://n.example/a", "published_at": 1735689600}]}',
        '{"results": [{"title": "t", "url": "https://n.example/a", "published_at": ""}]}',
        '{"results": [{"title": "t", "url": "https://n.example/a", "published_at": false}]}',
        '{"results": [{"title": "t", "url": "https://n.example/a", "published_at": "soon"}]}',
    ):
        entry.write_text(broken, encoding="utf-8")
        assert not cached.is_cached(Q, **RANGE), broken

    entry.write_text(good, encoding="utf-8")
    assert cached.is_cached(Q, **RANGE)


def test_a_null_inside_results_is_refetched_not_raised(tmp_path):
    inner = StubNews(ARTICLES, honour_until=False)
    cached = CachedNews(inner, tmp_path, provider_name="stub")
    cached.search_news(Q, **RANGE)
    entry = next(p for p in tmp_path.iterdir() if p.suffix == ".json")
    entry.write_text('{"results": [null]}', encoding="utf-8")

    assert cached.search_news(Q, **RANGE) == ARTICLES
    assert (len(inner.calls), cached.hits) == (2, 0)
    assert cached.search_news(Q, **RANGE) == ARTICLES  # the entry was rewritten
    assert (len(inner.calls), cached.hits) == (2, 1)


def test_a_malformed_envelope_is_refetched_not_read_as_no_news(tmp_path):
    inner = StubNews(ARTICLES, honour_until=False)
    cached = CachedNews(inner, tmp_path, provider_name="stub")
    cached.search_news(Q, **RANGE)
    entry = next(p for p in tmp_path.iterdir() if p.suffix == ".json")

    for broken in ('{"results": {}}', '{"results": ""}'):
        entry.write_text(broken, encoding="utf-8")
        calls = len(inner.calls)
        assert cached.search_news(Q, **RANGE) == ARTICLES, broken
        assert len(inner.calls) == calls + 1


def test_an_entry_without_the_optional_fields_is_still_read(tmp_path):
    inner = StubNews(ARTICLES, honour_until=False)
    cached = CachedNews(inner, tmp_path, provider_name="stub")
    cached.search_news(Q, **RANGE)
    entry = next(p for p in tmp_path.iterdir() if p.suffix == ".json")
    entry.write_text(
        '{"results": [{"title": "t", "url": "https://n.example/a", "published_at": null}]}',
        encoding="utf-8",
    )

    [result] = cached.search_news(Q, **RANGE)
    assert (result.snippet, result.source_name, result.published_at) == ("", "", None)
    assert len(inner.calls) == 1
