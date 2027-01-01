import csv

import pytest
from conftest import StubNews, article

from offerkavach.backtest.cli import main

CASES = (
    "# test list, invented names\n"
    "company,outcome,offer_date,told_date,hiring_close_date,aliases,notes\n"
    "Alpha Placeholder Ltd,cancelled,2024-09-01,2025-03-01,2025-01-31,,\n"
    "Echo Placeholder Ltd,honoured,2024-09-01,,2025-01-31,,\n"
)
ARTICLES = [
    article("2024-10-01", "Alpha Placeholder lays off 300", "https://a.example/1"),
    article("2024-10-02", "Alpha Placeholder job cuts", "https://b.example/2"),
    article("2025-03-05", "Alpha Placeholder revokes campus offers", "https://c.example/3"),
]


@pytest.fixture
def paths(tmp_path):
    cases = tmp_path / "cases.csv"
    cases.write_text(CASES, encoding="utf-8")
    return cases, tmp_path / "out", tmp_path / "cache"


def run(paths, *extra, provider=None):
    cases, out, cache = paths
    argv = ["run", "--cases", str(cases), "--out", str(out), "--cache-dir", str(cache), *extra]
    return main(argv, provider=provider)


def test_run_writes_three_files_and_prints_estimate_and_verdict(paths, capsys):
    news = StubNews(ARTICLES, honour_until=False)
    assert run(paths, provider=news) == 0
    out = capsys.readouterr().out
    # Alpha: 1 Sep to 28 Feb weekly = 27 steps; Echo: 1 Sep to 1 Apr = 32 steps; 5 queries each
    assert "2 case(s), 295 searches planned: 0 already cached, up to 295 call(s)" in out
    assert out.index("searches planned") < out.index("[1/2] Alpha Placeholder Ltd")
    assert "GO: 1 of 1 bad cases (100%)" in out
    assert "Small samples make these rates rough" in out
    assert len(news.calls) == 295

    _, out_dir, _ = paths
    assert {p.name for p in out_dir.iterdir()} == {"report.md", "cases.csv", "evidence.csv"}
    with (out_dir / "evidence.csv").open(encoding="utf-8") as handle:
        urls = {row["url"] for row in csv.DictReader(handle)}
    assert urls == {"https://a.example/1", "https://b.example/2"}  # the March article never used


PAID = ("--provider", "contextdev", "--yes")


def test_rerun_costs_nothing_and_no_cache_calls_again(paths, capsys):
    assert run(paths, *PAID, provider=StubNews(ARTICLES)) == 0
    capsys.readouterr()

    second = StubNews(ARTICLES)
    assert run(paths, *PAID, provider=second) == 0
    out = capsys.readouterr().out
    assert second.calls == []
    assert "295 already cached, up to 0 call(s)" in out
    assert "Provider calls made: 0; served from cache: 295" in out

    third = StubNews(ARTICLES)
    assert run(paths, *PAID, "--no-cache", provider=third) == 0
    assert len(third.calls) == 295
    assert "0 already cached" in capsys.readouterr().out


def test_fake_provider_is_never_cached(paths, capsys):
    assert run(paths, provider=StubNews(ARTICLES)) == 0
    again = StubNews(ARTICLES)
    assert run(paths, provider=again) == 0
    assert len(again.calls) == 295
    assert not paths[2].exists()


def test_step_days_changes_the_estimate(paths, capsys):
    assert run(paths, "--step-days", "30", "--dry-run") == 0
    out = capsys.readouterr().out
    # Alpha: 1 Sep, 1 Oct, 31 Oct, 30 Nov, 30 Dec, 29 Jan, 28 Feb = 7 steps; Echo: 8 + end = 9
    assert "80 searches planned" in out
    assert not paths[1].exists()


def test_paid_provider_needs_yes_and_is_not_built_without_it(paths, capsys, monkeypatch):
    def explode(name):
        raise AssertionError("the provider must not be built before --yes")

    monkeypatch.setattr("offerkavach.backtest.cli.load_provider", explode)
    assert run(paths, "--provider", "contextdev") == 2
    captured = capsys.readouterr()
    assert "295 searches planned" in captured.out
    assert "--yes" in captured.err
    assert not paths[1].exists()

    news = StubNews(ARTICLES)
    assert run(paths, "--provider", "contextdev", "--yes", provider=news) == 0
    assert len(news.calls) == 295


def test_invalid_case_list_stops_the_run_unless_skip_invalid(paths, capsys):
    cases, out_dir, _ = paths
    cases.write_text(CASES + "Bad Row Ltd,cancelled,2024-09-01,,2025-01-31,,\n", encoding="utf-8")
    news = StubNews(ARTICLES)
    assert run(paths, provider=news) == 2
    err = capsys.readouterr().err
    assert "row 5: told_date is required" in err
    assert news.calls == [] and not out_dir.exists()

    assert run(paths, "--skip-invalid", provider=news) == 0
    assert (out_dir / "report.md").exists()


def test_validate_command(paths, capsys):
    cases, _, _ = paths
    assert main(["validate", "--cases", str(cases)]) == 0
    assert "2 valid case(s), 0 problem(s)" in capsys.readouterr().out
    cases.write_text("company\nX\n", encoding="utf-8")
    assert main(["validate", "--cases", str(cases)]) == 1


def test_unavailable_provider_is_reported_not_raised(paths, capsys, monkeypatch):
    def missing(name):
        raise NotImplementedError("backend 'fake' is not implemented yet")

    monkeypatch.setattr("offerkavach.backtest.cli.load_provider", missing)
    assert run(paths) == 2
    assert "cannot build provider 'fake'" in capsys.readouterr().err


def test_a_paid_provider_without_its_api_key_is_reported_not_raised(paths, capsys, monkeypatch):
    from offerkavach.config import get_settings
    from offerkavach.providers.factory import get_provider

    monkeypatch.setenv("CONTEXTDEV_API_KEY", "")
    monkeypatch.setenv("WEB_PROVIDER", "fake")  # restored after the test; the run changes it
    try:
        assert run(paths, "--provider", "contextdev", "--yes", "--no-cache") == 2
    finally:
        get_settings.cache_clear()
        get_provider.cache_clear()
    err = capsys.readouterr().err
    assert "cannot build provider 'contextdev'" in err and "CONTEXTDEV_API_KEY is not set" in err
    assert not paths[1].exists()


def test_a_negative_min_coverage_is_refused_at_the_command_line(paths, capsys):
    news = StubNews(ARTICLES)
    assert run(paths, "--min-coverage", "-1", provider=news) == 2
    assert "min_coverage must not be negative" in capsys.readouterr().err
    assert news.calls == [] and not paths[1].exists()
