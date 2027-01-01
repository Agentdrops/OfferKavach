"""The local demo command posts a correctly signed fake change to the API."""

from __future__ import annotations

from contextlib import contextmanager

import httpx
import respx
from monitoring_seed import add_college, add_company
from sqlalchemy import select

from offerkavach.db.models import Monitor
from offerkavach.monitoring import simulate
from offerkavach.monitoring.sync import sync_monitors
from offerkavach.providers.fake import FakeProvider


def use_session(monkeypatch, session_factory) -> None:
    @contextmanager
    def scope():
        with session_factory() as session:
            yield session

    monkeypatch.setattr(simulate, "session_scope", scope)


def test_posts_a_signed_change_for_the_companys_news_monitor(monkeypatch, session_factory, db):
    college = add_college(db)
    add_company(db, college, "Zentrix Labs", careers_url="https://zentrixlabs.example/careers")
    sync_monitors(db, college.id, FakeProvider())
    db.commit()
    search = db.scalars(select(Monitor).where(Monitor.kind == "search")).one()
    use_session(monkeypatch, session_factory)

    with respx.mock(assert_all_called=True) as router:
        route = router.post("http://api.test/api/v1/webhooks/fake").respond(
            200, json={"status": "accepted"}
        )
        code = simulate.main(
            ["  zentrix   LABS ", "--summary", "Layoffs", "--api", "http://api.test/"]
        )

    assert code == 0
    request: httpx.Request = route.calls.last.request
    fake = FakeProvider()
    assert fake.verify_webhook(request.headers, request.content, search.webhook_secret)
    change = fake.parse_webhook(request.headers, request.content)
    assert change.monitor_external_id == search.external_id
    assert change.summary == "Layoffs"


def test_says_so_when_the_company_has_no_monitor(monkeypatch, session_factory, capsys):
    use_session(monkeypatch, session_factory)
    with respx.mock(assert_all_called=False) as router:
        assert simulate.main(["Nobody Ltd", "--api", "http://api.test"]) == 1
        assert router.calls.call_count == 0
    assert "No active fake monitor" in capsys.readouterr().out


def test_the_same_company_name_in_two_colleges_needs_the_college(
    monkeypatch, session_factory, db, capsys
):
    fake = FakeProvider()
    wanted = None
    for college_name in ("North College", "South College"):
        college = add_college(db, college_name)
        company = add_company(db, college, "Zentrix Labs")
        sync_monitors(db, college.id, fake)
        wanted = company  # the second college's company
    db.commit()
    target = db.scalars(select(Monitor).where(Monitor.company_id == wanted.id)).one()
    use_session(monkeypatch, session_factory)

    with respx.mock(assert_all_called=False) as router:
        route = router.post("http://api.test/api/v1/webhooks/fake").respond(200, json={})

        assert simulate.main(["Zentrix Labs", "--api", "http://api.test"]) == 2
        message = capsys.readouterr().out
        assert "more than one college" in message and "--college" in message
        assert "'North College'" in message and "'South College'" in message
        assert route.call_count == 0  # nothing is sent on a guess

        code = simulate.main(
            ["Zentrix Labs", "--college", " south  COLLEGE", "--api", "http://api.test"]
        )
        assert code == 0
        request = route.calls.last.request
        change = fake.parse_webhook(request.headers, request.content)
        assert change.monitor_external_id == target.external_id

        assert simulate.main(["Zentrix Labs", "--college", "West", "--api", "http://api.test"]) == 1
        assert "No active fake monitor for 'Zentrix Labs' at 'West'" in capsys.readouterr().out
