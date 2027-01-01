"""`sync_monitors`: provider monitors follow a college's companies."""

from __future__ import annotations

import pytest
from monitoring_seed import add_college, add_company
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from offerkavach.contracts.ports import MonitorHandle, MonitorSpec, ProviderError
from offerkavach.db.models import Monitor, Offer
from offerkavach.monitoring.sync import news_query, sync_monitors
from offerkavach.providers.fake import FakeProvider

CAREERS = "https://zentrixlabs.example/careers"
HOOK = "https://api.college.example/api/v1/webhooks/fake"


def monitors(db: Session, *, active: bool | None = None) -> list[Monitor]:
    query = select(Monitor).order_by(Monitor.kind, Monitor.target)
    if active is not None:
        query = query.where(Monitor.active.is_(active))
    return list(db.scalars(query))


def test_creates_a_news_monitor_and_a_careers_page_monitor(db: Session, fake: FakeProvider):
    college = add_college(db)
    company = add_company(db, college, "Zentrix Labs", careers_url=CAREERS)

    result = sync_monitors(db, college.id, fake)

    assert result == {
        "provider": "fake",
        "companies": 1,
        "created": 2,
        "deactivated": 0,
        "unchanged": 0,
        "errors": [],
    }
    page, search = monitors(db)
    assert (page.kind, page.target) == ("page", CAREERS)
    assert (search.kind, search.target) == ("search", news_query("Zentrix Labs"))
    for row in (page, search):
        assert row.company_id == company.id
        assert row.provider == "fake" and row.active is True
        assert row.webhook_secret == FakeProvider.secret_for(row.external_id)
        assert fake.monitors[row.external_id].webhook_url == HOOK
        assert fake.monitors[row.external_id].schedule_hours == 24


def test_the_news_monitor_asks_about_the_risks_that_matter(db: Session, fake: FakeProvider):
    college = add_college(db)
    add_company(db, college, 'Zentrix  "Labs"')
    sync_monitors(db, college.id, fake)

    [spec] = fake.monitors.values()
    assert spec.target.startswith('"Zentrix Labs" ')
    assert "India" in spec.target
    text = spec.instructions.lower()
    for topic in ("layoffs", "hiring freeze", "onboarding", "revoked", "shutting down", "india"):
        assert topic in text
    assert fake.search_news(spec.target)  # the query the monitor runs finds the company's news


def test_a_company_without_a_careers_page_gets_only_the_news_monitor(db, fake: FakeProvider):
    college = add_college(db)
    add_company(db, college, "Nimbus Kart", careers_url="   ")
    assert sync_monitors(db, college.id, fake)["created"] == 1
    assert [m.kind for m in monitors(db)] == ["search"]


def test_running_twice_creates_nothing_new(db: Session, fake: FakeProvider):
    college = add_college(db)
    add_company(db, college, "Zentrix Labs", careers_url=CAREERS)
    add_company(db, college, "Nimbus Kart")
    first = sync_monitors(db, college.id, fake)
    db.commit()

    second = sync_monitors(db, college.id, fake)

    assert first["created"] == 3
    assert (second["created"], second["deactivated"], second["unchanged"]) == (0, 0, 3)
    assert len(monitors(db)) == 3 and len(fake.monitors) == 3


def test_does_not_commit(db: Session, fake: FakeProvider):
    college = add_college(db)
    add_company(db, college, "Zentrix Labs")
    db.commit()
    sync_monitors(db, college.id, fake)
    db.rollback()
    assert monitors(db) == []


def test_a_company_with_no_offers_is_not_watched(db: Session, fake: FakeProvider):
    college = add_college(db)
    add_company(db, college, "Zentrix Labs", offers=0)
    result = sync_monitors(db, college.id, fake)
    assert (result["companies"], result["created"]) == (1, 0)
    assert monitors(db) == [] and fake.monitors == {}


def test_monitors_are_switched_off_when_a_company_loses_its_offers(db, fake: FakeProvider):
    college = add_college(db)
    gone = add_company(db, college, "Zentrix Labs", careers_url=CAREERS)
    add_company(db, college, "Nimbus Kart")
    sync_monitors(db, college.id, fake)
    db.execute(delete(Offer).where(Offer.company_id == gone.id))

    result = sync_monitors(db, college.id, fake)

    assert (result["created"], result["deactivated"], result["unchanged"]) == (0, 2, 1)
    assert {m.company_id for m in monitors(db, active=False)} == {gone.id}
    assert len(monitors(db, active=True)) == 1
    assert len(fake.monitors) == 1  # removed on the provider's side too
    assert sync_monitors(db, college.id, fake)["deactivated"] == 0  # and that is stable


def test_offers_coming_back_switch_the_monitor_on_again(db: Session, fake: FakeProvider):
    college = add_college(db)
    company = add_company(db, college, "Zentrix Labs")
    sync_monitors(db, college.id, fake)
    db.execute(delete(Offer).where(Offer.company_id == company.id))
    sync_monitors(db, college.id, fake)
    add_company_offer = Offer(
        college_id=college.id,
        company_id=company.id,
        role="Analyst",
        student_count=3,
        joining_date=company.created_at.date(),
        season="2026-27",
    )
    db.add(add_company_offer)
    db.flush()

    result = sync_monitors(db, college.id, fake)

    # the fake hands back the same id for the same spec: the old row is reused, not duplicated
    assert result["created"] == 1
    [row] = monitors(db)
    assert row.active is True


def test_a_changed_careers_page_replaces_the_page_monitor(db: Session, fake: FakeProvider):
    college = add_college(db)
    company = add_company(db, college, "Zentrix Labs", careers_url=CAREERS)
    sync_monitors(db, college.id, fake)
    company.careers_url = "https://zentrixlabs.example/jobs"

    result = sync_monitors(db, college.id, fake)

    assert (result["created"], result["deactivated"], result["unchanged"]) == (1, 1, 1)
    targets = {m.target for m in monitors(db, active=True) if m.kind == "page"}
    assert targets == {"https://zentrixlabs.example/jobs"}
    assert {s.target for s in fake.monitors.values() if s.kind == "page"} == targets

    company.careers_url = None
    assert sync_monitors(db, college.id, fake)["deactivated"] == 1
    assert [m.kind for m in monitors(db, active=True)] == ["search"]


def test_only_the_given_college_is_touched(db: Session, fake: FakeProvider):
    mine, other = add_college(db, "Mine"), add_college(db, "Other")
    add_company(db, mine, "Zentrix Labs")
    theirs = add_company(db, other, "Zentrix Labs")
    sync_monitors(db, other.id, fake)
    db.execute(delete(Offer).where(Offer.company_id == theirs.id))

    result = sync_monitors(db, mine.id, fake)

    # same company name in two colleges: each gets its own monitor, and the other college's
    # now-unwanted monitor is left for its own sync
    assert (result["companies"], result["created"], result["deactivated"]) == (1, 1, 0)
    assert len(monitors(db, active=True)) == 2
    assert len({m.external_id for m in monitors(db)}) == 2


def test_monitors_of_another_provider_are_left_alone(db: Session, fake: FakeProvider):
    college = add_college(db)
    company = add_company(db, college, "Zentrix Labs")
    old = Monitor(
        company_id=company.id,
        provider="contextdev",
        external_id="mon_1",
        kind="search",
        target=news_query("Zentrix Labs"),
        webhook_secret="whsec_1",
    )
    db.add(old)
    db.flush()

    result = sync_monitors(db, college.id, fake)

    assert (result["created"], result["deactivated"]) == (1, 0)
    assert old.active is True


class FlakyProvider(FakeProvider):
    """Fails on request, to show a provider failure does not undo the rest of a sync."""

    def __init__(self) -> None:
        super().__init__()
        self.fail_create_for: str | None = None
        self.fail_delete = False

    def create_monitor(self, spec: MonitorSpec) -> MonitorHandle:
        if self.fail_create_for and self.fail_create_for in spec.name:
            raise ProviderError("rate limited", retryable=True)
        return super().create_monitor(spec)

    def delete_monitor(self, external_id: str) -> None:
        if self.fail_delete:
            raise ProviderError("forbidden", retryable=False)
        super().delete_monitor(external_id)


def test_a_failed_create_is_reported_and_the_next_run_fills_the_gap(db: Session):
    provider = FlakyProvider()
    college = add_college(db)
    add_company(db, college, "Zentrix Labs")
    broken = add_company(db, college, "Nimbus Kart")
    provider.fail_create_for = "Nimbus Kart"

    result = sync_monitors(db, college.id, provider)

    assert result["created"] == 1
    assert result["errors"] == [
        {
            "company_id": broken.id,
            "kind": "search",
            "action": "create",
            "message": "rate limited",
            "retryable": True,
        }
    ]
    provider.fail_create_for = None
    again = sync_monitors(db, college.id, provider)
    assert (again["created"], again["unchanged"], again["errors"]) == (1, 1, [])


def test_a_failed_delete_keeps_the_monitor_active_so_it_is_tried_again(db: Session):
    provider = FlakyProvider()
    college = add_college(db)
    company = add_company(db, college, "Zentrix Labs")
    sync_monitors(db, college.id, provider)
    db.execute(delete(Offer).where(Offer.company_id == company.id))
    provider.fail_delete = True

    result = sync_monitors(db, college.id, provider)

    assert result["deactivated"] == 0
    assert result["errors"][0]["action"] == "delete" and not result["errors"][0]["retryable"]
    assert monitors(db)[0].active is True
    provider.fail_delete = False
    assert sync_monitors(db, college.id, provider)["deactivated"] == 1


def test_uses_the_configured_provider_when_none_is_given(db, fake, monkeypatch):
    monkeypatch.setattr("offerkavach.providers.factory.get_provider", lambda: fake)
    college = add_college(db)
    add_company(db, college, "Zentrix Labs")
    assert sync_monitors(db, college.id)["created"] == 1
    assert len(fake.monitors) == 1


def test_an_unknown_college_is_an_empty_sync(db: Session, fake: FakeProvider):
    assert sync_monitors(db, "no-such-college", fake)["companies"] == 0


@pytest.mark.parametrize("base", ["https://api.college.example", "https://api.college.example/"])
def test_webhook_url_has_no_double_slash(monkeypatch, base: str):
    from offerkavach.config import get_settings
    from offerkavach.monitoring.sync import webhook_url

    monkeypatch.setenv("PUBLIC_API_BASE_URL", base)
    get_settings.cache_clear()
    assert webhook_url("contextdev") == "https://api.college.example/api/v1/webhooks/contextdev"
