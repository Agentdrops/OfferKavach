from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from conftest import StubNews, article, make_case

from offerkavach.backtest.classifier import KeywordClassifier
from offerkavach.backtest.replay import (
    ReplayConfig,
    build_queries,
    plan_searches,
    published_day,
    replay_case,
    step_dates,
    usable,
    walk_end,
)
from offerkavach.contracts.domain import Status
from offerkavach.contracts.ports import ProviderError, SearchResult

CLASSIFIER = KeywordClassifier()


def run(case, articles, *, honour_until=True, **config):
    news = StubNews(articles, honour_until=honour_until)
    return replay_case(case, news, CLASSIFIER, ReplayConfig(**config)), news


# ---------- the walk ----------


def test_step_dates_are_weekly_and_always_include_the_end():
    steps = step_dates(date(2025, 1, 1), date(2025, 1, 20), 7)
    assert steps == [date(2025, 1, 1), date(2025, 1, 8), date(2025, 1, 15), date(2025, 1, 20)]
    assert step_dates(date(2025, 1, 1), date(2025, 1, 15), 7)[-1] == date(2025, 1, 15)
    assert step_dates(date(2025, 1, 1), date(2025, 1, 1), 7) == [date(2025, 1, 1)]


def test_bad_cases_stop_the_day_before_students_were_told():
    case = make_case(offer="2024-09-01", told="2025-03-01")
    assert walk_end(case, ReplayConfig()) == date(2025, 2, 28)


def test_honoured_cases_run_past_hiring_close():
    case = make_case(outcome="honoured", told=None, close="2025-01-31")
    assert walk_end(case, ReplayConfig(honoured_grace_days=30)) == date(2025, 3, 2)


def test_queries_cover_every_name_and_topic():
    queries = build_queries(make_case(aliases=("ExGrocer", "Example Grocer")))
    assert len(queries) == 10
    assert '"Example Grocer" layoffs India' in queries  # legal suffix dropped
    assert '"ExGrocer" offers revoked India' in queries
    assert {q.split('" ')[1] for q in queries} == {
        "layoffs India",
        "hiring freeze India",
        "onboarding delayed India",
        "offers revoked India",
        "shutdown India",
    }


def test_search_windows_do_not_overlap_and_until_is_the_step_date():
    case = make_case(offer="2024-09-01", told="2024-09-20")
    plan = plan_searches(case, ReplayConfig(step_days=7, window_days=90))
    windows = list(dict.fromkeys((s.since, s.until) for s in plan))
    assert windows == [
        (date(2024, 6, 3), date(2024, 9, 1)),  # first step looks back one rules window
        (date(2024, 9, 2), date(2024, 9, 8)),
        (date(2024, 9, 9), date(2024, 9, 15)),
        (date(2024, 9, 16), date(2024, 9, 19)),  # clamped to the day before told_date
    ]
    assert all(s.until == s.step for s in plan)
    assert len(plan) == 4 * 5


def test_provider_is_called_exactly_as_planned():
    case = make_case(offer="2024-09-01", told="2024-09-20")
    result, news = run(case, [])
    plan = plan_searches(case, ReplayConfig())
    assert [(q, s, u) for q, s, u, _ in news.calls] == [(p.query, p.since, p.until) for p in plan]
    assert result.searches == len(plan)
    assert max(u for _, _, u, _ in news.calls) < case.told_date


# ---------- the no-leak guarantee ----------

LAYOFF_A = "Example Grocer lays off 300 employees"
LAYOFF_B = "Job cuts at Example Grocer"


def test_usable_refuses_later_and_undated_results():
    step = date(2025, 1, 10)
    assert usable(article("2025-01-10", "t", "https://a.example/1"), step)
    assert not usable(article("2025-01-11", "t", "https://a.example/1"), step)
    assert not usable(article(None, "t", "https://a.example/1"), step)


def test_publish_day_is_the_india_calendar_day():
    late_evening_utc = SearchResult("t", "u", published_at=datetime(2025, 1, 10, 20, 0, tzinfo=UTC))
    assert published_day(late_evening_utc) == date(2025, 1, 11)
    assert not usable(late_evening_utc, date(2025, 1, 10))
    naive = SearchResult("t", "u", published_at=datetime(2025, 1, 10, 20, 0))  # read as UTC
    assert published_day(naive) == date(2025, 1, 11)


def test_later_news_cannot_leak_in_even_when_the_provider_ignores_until():
    """The provider returns everything it has on every call, including news from after
    told_date and undated pages. None of it may affect a status or appear as evidence early."""
    case = make_case(offer="2024-09-01", told="2025-03-01", close="2025-01-31")
    articles = [
        article("2025-02-10", LAYOFF_A, "https://a.example/1"),
        article("2025-02-12", LAYOFF_B, "https://b.example/2"),
        article("2025-03-01", "Example Grocer revokes campus offers", "https://c.example/3"),
        article("2025-04-01", "Example Grocer shuts down", "https://d.example/4"),
        article(None, "Example Grocer revokes campus offers", "https://e.example/undated"),
    ]
    result, _ = run(case, articles, honour_until=False)

    # nothing is seen before the first article's date
    for step in result.timeline:
        if step.step < date(2025, 2, 10):
            assert step.status is Status.NOT_ENOUGH_INFO, step
    assert result.first_warning.step == date(2025, 2, 16)  # first weekly step on/after 10 Feb
    assert result.first_warning.status is Status.PREPARE_BACKUP

    # every item was first used on or after its own publish day
    for e in result.evidence:
        assert e.published_at.date() <= e.first_seen_step
    urls = {e.url for e in result.evidence}
    assert urls == {"https://a.example/1", "https://b.example/2"}
    assert result.dropped_undated > 0 and result.dropped_later > 0

    # and the outcome is identical to a provider that filters by date properly
    honest, _ = run(case, articles, honour_until=True)
    assert [(s.step, s.status) for s in honest.timeline] == [
        (s.step, s.status) for s in result.timeline
    ]
    assert honest.dropped_later == 0


def test_status_on_a_step_uses_only_articles_published_by_that_step():
    case = make_case(offer="2024-09-01", told="2024-10-01")
    articles = [
        article("2024-09-10", LAYOFF_A, "https://a.example/1"),
        article("2024-09-20", LAYOFF_B, "https://b.example/2"),
    ]
    result, _ = run(case, articles, honour_until=False)
    by_step = {s.step: s for s in result.timeline}
    assert by_step[date(2024, 9, 8)].status is Status.NOT_ENOUGH_INFO
    assert by_step[date(2024, 9, 15)].status is Status.ASK_HR  # one source so far
    assert len(by_step[date(2024, 9, 15)].evidence_ids) == 1
    assert by_step[date(2024, 9, 22)].status is Status.PREPARE_BACKUP  # second source appears
    assert result.first_ask_hr.step == date(2024, 9, 15)
    assert result.first_prepare_backup.step == date(2024, 9, 22)


# ---------- lead time ----------


def test_lead_time_counts_days_from_the_warning_step_to_told_date():
    case = make_case(offer="2024-09-01", told="2025-03-01", close="2025-01-31")
    articles = [
        article("2024-11-05", LAYOFF_A, "https://a.example/1"),
        article("2025-02-05", LAYOFF_B, "https://b.example/2"),
    ]
    result, _ = run(case, articles)
    amber, red = result.first_ask_hr, result.first_prepare_backup
    assert amber.step == date(2024, 11, 10)  # weekly steps from 1 Sep: 3 Nov, 10 Nov
    assert result.lead_days(amber) == (date(2025, 3, 1) - date(2024, 11, 10)).days == 111
    assert result.before_hiring_close(amber)
    # red needs a second source; by then the first article is past the 90-day window?
    # 5 Nov + 90 days = 3 Feb, so on 9 Feb only the second article counts: still amber.
    assert red is None
    assert result.lead_days(red) is None and not result.before_hiring_close(red)
    assert [e.url for e in result.evidence_for(amber)] == ["https://a.example/1"]


def test_warning_after_hiring_closed_is_flagged_as_too_late_for_backups():
    case = make_case(offer="2024-09-01", told="2025-03-01", close="2025-01-31")
    articles = [
        article("2025-02-03", LAYOFF_A, "https://a.example/1"),
        article("2025-02-04", LAYOFF_B, "https://b.example/2"),
    ]
    result, _ = run(case, articles)
    red = result.first_prepare_backup
    assert red.step == date(2025, 2, 9)
    assert result.lead_days(red) == 20
    assert not result.before_hiring_close(red)


def test_news_from_before_offer_day_shows_on_offer_day():
    case = make_case(offer="2024-09-01", told="2025-03-01")
    articles = [
        article("2024-08-01", LAYOFF_A, "https://a.example/1"),
        article("2024-08-15", LAYOFF_B, "https://b.example/2"),
    ]
    result, _ = run(case, articles)
    assert result.first_prepare_backup.step == case.offer_date
    assert result.lead_days(result.first_prepare_backup) == 181


def test_news_on_told_date_itself_is_no_warning():
    case = make_case(offer="2024-09-01", told="2024-10-01")
    articles = [
        article("2024-10-01", "Example Grocer revokes campus offers", "https://a.example/1")
    ]
    result, _ = run(case, articles, honour_until=False)
    assert result.first_warning is None
    assert result.timeline[-1].step == date(2024, 9, 30)


def test_step_size_changes_when_the_officer_would_have_seen_it():
    case = make_case(offer="2024-09-01", told="2024-12-01")
    articles = [article("2024-09-03", LAYOFF_A, "https://a.example/1")]
    weekly, _ = run(case, articles, step_days=7)
    daily, _ = run(case, articles, step_days=1)
    assert weekly.first_warning.step == date(2024, 9, 8)
    assert daily.first_warning.step == date(2024, 9, 3)


# ---------- honoured cases ----------


def test_honoured_case_with_layoff_news_is_a_false_alarm():
    case = make_case("Demo IT Services Ltd", "honoured", "2024-09-01", None, "2025-01-31")
    articles = [
        article("2024-10-02", "Demo IT Services lays off 2% of staff", "https://a.example/1"),
        article("2024-10-03", "Demo IT Services to cut 500 jobs", "https://b.example/2"),
    ]
    result, _ = run(case, articles)
    assert result.first_prepare_backup.step == date(2024, 10, 6)
    assert result.first_ask_hr is None  # both articles age out of the window in the same week
    assert result.lead_days(result.first_warning) is None  # there is no told_date
    assert result.final_status is Status.NOT_ENOUGH_INFO
    assert result.timeline[-1].step == date(2025, 1, 31) + timedelta(days=60)


def test_honoured_case_with_reassurance_and_quiet_news_is_never_flagged():
    case = make_case("Mock Analytics Pvt Ltd", "honoured", "2024-09-01", None, "2025-01-31")
    articles = [
        article("2024-10-02", "Mock Analytics denies hiring freeze", "https://a.example/1"),
        article("2024-10-03", "Mock Analytics will honour all offers", "https://b.example/2"),
        article("2024-10-04", "Mock Analytics to hire 200 freshers", "https://c.example/3"),
        article(
            "2024-10-05",
            "Other Mart lays off 900",
            "https://d.example/4",
            "Mock Analytics was not affected.",
        ),
    ]
    result, _ = run(case, articles)
    assert result.first_warning is None
    statuses = {s.status for s in result.timeline}
    assert statuses == {Status.NOT_ENOUGH_INFO, Status.NO_WARNING_SIGNS}
    assert len(result.evidence) == 4 and not any(e.supports_risk for e in result.evidence)


# ---------- provider failures ----------


class Flaky:
    def __init__(self, failures, retryable):
        self.failures, self.retryable, self.calls = failures, retryable, 0

    def search_news(self, query, *, since=None, until=None, limit=10):
        self.calls += 1
        if self.calls <= self.failures:
            raise ProviderError("boom", retryable=self.retryable)
        return []


def test_retryable_errors_are_retried_and_others_fail_the_case():
    case = make_case(offer="2024-09-01", told="2024-09-05")
    waits = []
    ok = replay_case(case, Flaky(2, True), CLASSIFIER, sleep=waits.append)
    assert ok.error is None and len(waits) == 2

    failed = replay_case(case, Flaky(1, False), CLASSIFIER, sleep=waits.append)
    assert "boom" in failed.error and failed.timeline == []


def test_config_rejects_nonsense():
    with pytest.raises(ValueError):
        ReplayConfig(step_days=0)


@pytest.mark.parametrize(
    "bad", [{"min_coverage": -1}, {"retries": -1}, {"retry_wait_seconds": -0.5}]
)
def test_config_rejects_negative_values(bad):
    with pytest.raises(ValueError, match="must not be negative"):
        ReplayConfig(**bad)
    assert ReplayConfig(min_coverage=0).min_coverage == 0  # zero means "no minimum"


def test_evidence_is_sorted_when_publish_times_mix_naive_and_aware():
    from offerkavach.backtest.replay import CaseResult, EvidenceRecord, StepStatus
    from offerkavach.contracts.domain import SignalType

    def record(name: str, published: datetime) -> EvidenceRecord:
        return EvidenceRecord(
            id=name,
            company="Example Grocer",
            url=f"https://n.example/{name}",
            title=name,
            snippet="",
            source_name="n",
            published_at=published,
            first_seen_step=date(2025, 1, 10),
            query="q",
            signal_type=SignalType.LAYOFFS,
            supports_risk=True,
            classifier_reason="",
        )

    ist = timezone(timedelta(hours=5, minutes=30))
    late = record("late", datetime(2025, 1, 3, 12, 0))  # naive: read as UTC
    early = record("early", datetime(2025, 1, 2, 9, 0, tzinfo=UTC))
    middle = record("middle", datetime(2025, 1, 3, 16, 0, tzinfo=ist))  # 10:30 UTC
    result = CaseResult(case=make_case(), walk_end=date(2025, 2, 1), evidence=[late, early, middle])
    step = StepStatus(date(2025, 1, 10), Status.ASK_HR, "", ("late", "early", "middle"))

    assert [e.id for e in result.evidence_for(step)] == ["early", "middle", "late"]


@pytest.mark.parametrize(
    "bad",
    [
        {"retries": float("nan")},  # would never reach the retry limit
        {"retries": float("inf")},
        {"retries": 1.5},
        {"retries": True},
        {"retry_wait_seconds": float("nan")},
        {"retry_wait_seconds": float("inf")},  # would crash in the sleep between tries
        {"retry_wait_seconds": "2"},
        {"retry_wait_seconds": 10**400},  # too large to be a float: isfinite raises on it
        {"retry_wait_seconds": 10**30},  # a float, but more than time.sleep accepts
        {"retry_wait_seconds": 1e300},
    ],
)
def test_config_rejects_retry_values_that_are_not_finite_numbers(bad):
    with pytest.raises(ValueError):
        ReplayConfig(**bad)
    assert ReplayConfig(retries=0, retry_wait_seconds=0).retries == 0
    assert ReplayConfig(retry_wait_seconds=3).retry_wait_seconds == 3
    assert ReplayConfig(retry_wait_seconds=3600).retry_wait_seconds == 3600
