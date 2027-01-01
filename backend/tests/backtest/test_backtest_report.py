import csv
from datetime import date

import pytest
from conftest import StubNews, article, make_case

from offerkavach.backtest.classifier import KeywordClassifier
from offerkavach.backtest.replay import ReplayConfig, replay_case
from offerkavach.backtest.report import (
    SMALL_SAMPLE_NOTE,
    Rate,
    Thresholds,
    render_markdown,
    summarise,
    write_reports,
)
from offerkavach.contracts.domain import Status


def layoffs(name, day, site):
    return article(day, f"{name} lays off 300 employees", f"https://{site}.example/{name[:4]}")


def synthetic_results():
    """Four bad and three honoured cases with hand-worked answers.

    Offers on 2024-09-01 (a Sunday; weekly steps fall on Sundays), hiring closes 2025-01-31.

    bad  Alpha : two sources on 1-2 Oct -> red 6 Oct; told 1 Mar  -> 146 days, before close
    bad  Bravo : one source 14 Jan      -> amber 19 Jan; told 1 Mar ->  41 days, before close
    bad  Charl : two sources 10-11 Feb  -> red 16 Feb; told 1 Mar  ->  13 days, after close
    bad  Delta : nothing                -> never warned
    good Echo  : two sources            -> red (false alarm)
    good Foxtr : one source             -> amber (false alarm)
    good Golf  : only reassuring news   -> never flagged
    """
    cases = [
        make_case("Alpha Placeholder Ltd", "cancelled", told="2025-03-01"),
        make_case("Bravo Placeholder Ltd", "delayed", told="2025-03-01"),
        make_case("Charlie Placeholder Ltd", "cancelled", told="2025-03-01"),
        make_case("Delta Placeholder Ltd", "cancelled", told="2025-03-01"),
        make_case("Echo Placeholder Ltd", "honoured", told=None),
        make_case("Foxtrot Placeholder Ltd", "honoured", told=None),
        make_case("Golf Placeholder Ltd", "honoured", told=None),
    ]
    articles = [
        layoffs("Alpha Placeholder", "2024-10-01", "a"),
        layoffs("Alpha Placeholder", "2024-10-02", "b"),
        layoffs("Bravo Placeholder", "2025-01-14", "a"),
        layoffs("Charlie Placeholder", "2025-02-10", "a"),
        layoffs("Charlie Placeholder", "2025-02-11", "b"),
        layoffs("Echo Placeholder", "2024-11-01", "a"),
        layoffs("Echo Placeholder", "2024-11-02", "b"),
        layoffs("Foxtrot Placeholder", "2024-11-01", "a"),
        article("2024-11-01", "Golf Placeholder will honour all offers", "https://a.example/golf"),
    ]
    news = StubNews(articles)
    return [replay_case(c, news, KeywordClassifier(), ReplayConfig()) for c in cases]


def test_per_case_numbers_on_the_synthetic_set():
    alpha, bravo, charlie, delta, echo, foxtrot, golf = synthetic_results()
    assert alpha.first_prepare_backup.step == date(2024, 10, 6)
    assert alpha.lead_days(alpha.first_warning) == 146
    assert bravo.first_warning.status is Status.ASK_HR and bravo.first_prepare_backup is None
    assert bravo.lead_days(bravo.first_warning) == 41 and bravo.before_hiring_close(
        bravo.first_warning
    )
    assert charlie.lead_days(charlie.first_warning) == 13
    assert not charlie.before_hiring_close(charlie.first_warning)
    assert delta.first_warning is None
    assert echo.first_prepare_backup and foxtrot.first_ask_hr and not foxtrot.first_prepare_backup
    assert golf.first_warning is None


def test_aggregate_numbers_on_the_synthetic_set():
    s = summarise(synthetic_results())
    assert (s.bad, s.honoured, s.failed) == (4, 3, 0)

    a = s.amber_or_red
    assert (a.warned_8_weeks.hits, a.warned_8_weeks.total) == (1, 4)  # Alpha
    assert (a.warned_4_weeks.hits, a.warned_4_weeks.total) == (2, 4)  # Alpha, Bravo
    assert a.warned_before_hiring_close == Rate(2, 4)  # Alpha, Bravo
    assert a.warned_at_all == Rate(3, 4)
    assert sorted(a.lead_days) == [13, 41, 146] and a.median_lead_days == 41

    r = s.red
    assert r.warned_8_weeks == Rate(1, 4) and r.warned_4_weeks == Rate(1, 4)
    assert r.warned_before_hiring_close == Rate(1, 4) and r.warned_at_all == Rate(2, 4)
    assert r.median_lead_days == (13 + 146) / 2

    assert s.false_alarm_red == Rate(1, 3)  # Echo
    assert s.false_alarm_amber == Rate(1, 3)  # Foxtrot
    assert s.false_alarm_any == Rate(2, 3)

    # 25% warned 8+ weeks ahead (< 60%) and 1 in 3 red false alarms (not fewer than 1 in 3)
    assert s.verdict == "NO-GO"
    assert "1 of 4 bad cases (25%)" in s.verdict_line and "not met" in s.verdict_line


def test_thresholds_move_the_verdict():
    results = synthetic_results()
    loose = Thresholds(min_warned_share=0.5, warning_weeks=4, max_red_false_alarm_rate=0.5)
    s = summarise(results, loose)
    assert s.verdict == "GO" and "2 of 4" in s.verdict_line and "4 weeks" in s.verdict_line

    # the red false-alarm limit is strict: exactly one in three is not "fewer than one in three"
    s = summarise(results, Thresholds(min_warned_share=0.5, warning_weeks=4))
    assert s.verdict == "NO-GO"

    # counting red warnings only, just Alpha is in time
    red_only = Thresholds(
        min_warned_share=0.5, warning_weeks=4, max_red_false_alarm_rate=0.5, warning_level="red"
    )
    assert summarise(results, red_only).verdict == "NO-GO"

    with pytest.raises(ValueError):
        Thresholds(min_warned_share=60)


def test_verdict_needs_both_kinds_of_case_and_skips_failed_ones():
    results = synthetic_results()
    only_bad = summarise(results[:4])
    assert only_bad.verdict == "CANNOT DECIDE" and "honoured" in only_bad.verdict_line
    assert summarise(results[4:]).verdict == "CANNOT DECIDE"

    results[0].error = "search failed"
    s = summarise(results)
    assert (s.bad, s.failed) == (3, 1)
    assert s.amber_or_red.warned_8_weeks == Rate(0, 3)
    assert any("failed" in n for n in s.notes)


def test_rate_shows_count_share_and_a_wide_range_for_small_samples():
    rate = Rate(3, 5)
    assert rate.share == 0.6
    low, high = rate.interval
    assert 0.2 < low < 0.3 and 0.85 < high < 0.95  # Wilson interval for 3 of 5
    assert str(rate) == "3 of 5 (60%; 95% range 23% to 88%)"
    assert Rate(0, 0).share is None and str(Rate(0, 0)) == "no cases"


def test_files_are_written_with_urls_dates_and_the_small_sample_warning(tmp_path):
    results = synthetic_results()
    summary = summarise(results)
    paths = write_reports(tmp_path / "out", results, summary, {"Provider": "stub"})

    report = paths["report"].read_text(encoding="utf-8")
    assert report == render_markdown(results, summary, {"Provider": "stub"})
    assert SMALL_SAMPLE_NOTE in report and summary.verdict_line in report
    assert "### Alpha Placeholder Ltd (cancelled)" in report
    assert "First red (prepare backup): 2024-10-06, 146 days (20.9 weeks) before" in report
    assert "<https://a.example/Alph>" in report and "<https://b.example/Alph>" in report
    assert "First amber (ask HR): 2025-02-16" not in report
    assert "NOT before hiring closed" in report  # Charlie
    assert "This is a false alarm" in report  # Echo, Foxtrot
    assert "Delta Placeholder Ltd" in report.split("search-recall")[1].splitlines()[0]

    with paths["cases"].open(encoding="utf-8") as handle:
        rows = {r["company"]: r for r in csv.DictReader(handle)}
    assert len(rows) == 7
    alpha = rows["Alpha Placeholder Ltd"]
    assert alpha["first_prepare_backup_date"] == "2024-10-06"
    # both articles leave the 90-day window between the 29 Dec and 5 Jan steps: never amber
    assert alpha["first_ask_hr_date"] == ""
    assert alpha["final_status"] == "not_enough_info"
    assert alpha["first_warning_status"] == "prepare_backup"
    assert alpha["lead_days_first_warning"] == "146"
    assert alpha["first_warning_before_hiring_close"] == "yes"
    assert alpha["first_warning_urls"] == "https://a.example/Alph https://b.example/Alph"
    assert rows["Charlie Placeholder Ltd"]["first_warning_before_hiring_close"] == "no"
    assert rows["Delta Placeholder Ltd"]["first_warning_date"] == ""
    assert rows["Echo Placeholder Ltd"]["lead_days_first_warning"] == ""

    with paths["evidence"].open(encoding="utf-8") as handle:
        evidence = list(csv.DictReader(handle))
    assert len(evidence) == 9
    golf = next(e for e in evidence if e["company"] == "Golf Placeholder Ltd")
    assert golf["signal_type"] == "company_statement" and golf["supports_risk"] == "no"
    assert golf["url"] == "https://a.example/golf"
    assert golf["published_at"].startswith("2024-11-01") and golf["first_seen_step"] == "2024-11-03"
    used = [e for e in evidence if e["in_first_warning"] == "yes"]
    assert len(used) == 2 + 1 + 2 + 2 + 1
