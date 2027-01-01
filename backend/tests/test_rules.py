from datetime import UTC, datetime, timedelta

from offerkavach.contracts.domain import SignalType, Status
from offerkavach.services.rules import RuleEvidence, evaluate, source_key

NOW = datetime(2026, 12, 31, tzinfo=UTC)


def ev(i, signal, url, risk=True, days_ago=1):
    return RuleEvidence(str(i), signal, url, risk, NOW - timedelta(days=days_ago))


def test_source_key_uses_registrable_domain():
    assert source_key("https://m.economictimes.com/a") == source_key("https://economictimes.com/b")
    assert source_key("https://timesofindia.indiatimes.com/x") == "indiatimes.com"


def test_red_needs_two_sources_and_a_strong_signal():
    out = evaluate(
        [ev(1, SignalType.LAYOFFS, "https://a.com/1"), ev(2, SignalType.OTHER, "https://b.com/2")],
        now=NOW,
    )
    assert out.status is Status.PREPARE_BACKUP
    assert out.evidence_ids == ("1", "2")


def test_two_articles_from_one_site_are_amber():
    out = evaluate(
        [
            ev(1, SignalType.LAYOFFS, "https://a.com/1"),
            ev(2, SignalType.LAYOFFS, "https://a.com/2"),
        ],
        now=NOW,
    )
    assert out.status is Status.ASK_HR


def test_two_sources_without_strong_signal_are_amber():
    out = evaluate(
        [
            ev(1, SignalType.CAREERS_PAGE_CHANGE, "https://a.com/1"),
            ev(2, SignalType.FUNDING_TROUBLE, "https://b.com/2"),
        ],
        now=NOW,
    )
    assert out.status is Status.ASK_HR


def test_old_evidence_is_ignored():
    out = evaluate([ev(1, SignalType.LAYOFFS, "https://a.com/1", days_ago=200)], now=NOW)
    assert out.status is Status.NOT_ENOUGH_INFO


def test_grey_when_little_coverage_and_green_when_enough():
    calm = [ev(i, SignalType.HIRING_ACTIVE, f"https://s{i}.com/x", risk=False) for i in range(3)]
    assert evaluate(calm[:2], now=NOW).status is Status.NOT_ENOUGH_INFO
    assert evaluate(calm, now=NOW).status is Status.NO_WARNING_SIGNS
