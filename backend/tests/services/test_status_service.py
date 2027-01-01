from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from offerkavach.contracts.domain import Status
from offerkavach.services.status import recompute_company_status
from tests.api.seeding import add_company, add_evidence

NOW = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def company(db, tenant):
    return add_company(db, tenant)


def recent(days: int = 1) -> datetime:
    return NOW - timedelta(days=days)


def test_no_evidence_is_not_enough_info(db, company):
    assert recompute_company_status(db, company.id, now=NOW) is Status.NOT_ENOUGH_INFO
    assert company.status == "not_enough_info"
    assert company.status_reason == "0 item(s) in the last 90 days, need 3"
    assert company.status_updated_at == NOW


def test_two_sources_with_a_strong_signal_is_prepare_backup(db, company):
    add_evidence(db, company, "https://news.one.com/a", captured_at=recent())
    add_evidence(
        db, company, "https://www.two.in/b", signal_type="funding_trouble", captured_at=recent()
    )
    add_evidence(
        db, company, "https://acme.com/c", signal_type="hiring_active", supports_risk=False,
        captured_at=recent(),
    )  # fmt: skip
    assert recompute_company_status(db, company.id, now=NOW) is Status.PREPARE_BACKUP
    assert company.status == "prepare_backup"
    assert company.status_reason == "2 independent sources, 1 strong signal(s)"


def test_one_source_is_ask_hr(db, company):
    first = add_evidence(db, company, "https://news.one.com/a", captured_at=recent())
    second = add_evidence(db, company, "https://m.one.com/b", captured_at=recent())
    assert recompute_company_status(db, company.id, now=NOW) is Status.ASK_HR
    assert company.status_reason  # in words, with no internal ids
    assert first.id not in company.status_reason and second.id not in company.status_reason


def test_old_evidence_falls_out_of_the_window(db, company):
    add_evidence(db, company, "https://news.one.com/a", captured_at=recent(91))
    add_evidence(db, company, "https://news.two.com/b", captured_at=recent(120))
    assert recompute_company_status(db, company.id, now=NOW) is Status.NOT_ENOUGH_INFO


def test_enough_reassuring_evidence_is_no_warning_signs(db, company):
    for n in range(3):
        add_evidence(
            db, company, f"https://site{n}.com/x", signal_type="hiring_active",
            supports_risk=False, captured_at=recent(),
        )  # fmt: skip
    assert recompute_company_status(db, company.id, now=NOW) is Status.NO_WARNING_SIGNS
    assert "evidence:" not in company.status_reason


def test_uses_configured_window_and_coverage(db, company, monkeypatch, settings_env):
    from offerkavach.config import get_settings

    monkeypatch.setenv("RULES_WINDOW_DAYS", "10")
    monkeypatch.setenv("RULES_MIN_COVERAGE", "1")
    get_settings.cache_clear()
    add_evidence(db, company, "https://news.one.com/a", captured_at=recent(11))
    add_evidence(
        db, company, "https://acme.com/c", signal_type="hiring_active", supports_risk=False,
        captured_at=recent(2),
    )  # fmt: skip
    assert recompute_company_status(db, company.id, now=NOW) is Status.NO_WARNING_SIGNS


def test_other_companies_evidence_is_ignored(db, tenant, company):
    other = add_company(db, tenant, "Globex")
    add_evidence(db, other, "https://news.one.com/a", captured_at=recent())
    add_evidence(db, other, "https://news.two.com/b", captured_at=recent())
    assert recompute_company_status(db, company.id, now=NOW) is Status.NOT_ENOUGH_INFO
    assert recompute_company_status(db, other.id, now=NOW) is Status.PREPARE_BACKUP


def test_unknown_signal_type_counts_as_other(db, company):
    add_evidence(db, company, "https://news.one.com/a", signal_type="mystery", captured_at=recent())
    assert recompute_company_status(db, company.id, now=NOW) is Status.ASK_HR


def test_does_not_commit(db, company, session_factory):
    add_evidence(db, company, "https://news.one.com/a", captured_at=recent())
    recompute_company_status(db, company.id, now=NOW)
    db.rollback()
    db.refresh(company)
    assert company.status == "not_enough_info"
    assert company.status_updated_at is None


def test_defaults_now_and_rejects_unknown_company(db, company):
    before = datetime.now(UTC)
    recompute_company_status(db, company.id)
    assert company.status_updated_at >= before
    with pytest.raises(LookupError):
        recompute_company_status(db, "missing")
