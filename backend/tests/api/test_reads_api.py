from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from offerkavach.contracts.domain import JobType
from offerkavach.db.models import Alert, Company
from tests.api.seeding import (
    FUTURE,
    add_alert,
    add_backup_lead,
    add_company,
    add_evidence,
    add_offer,
)
from tests.conftest import API

PAST = date.today() - timedelta(days=30)

COMPANY_SUMMARY_KEYS = {
    "id", "name", "domain", "status", "status_reason", "status_updated_at", "students_total",
    "next_joining_date", "open_alerts",
}  # fmt: skip
ALERT_SUMMARY_KEYS = {
    "id", "company_id", "company_name", "state", "proposed_status", "summary",
    "students_affected", "created_at", "updated_at",
}  # fmt: skip
EVIDENCE_KEYS = {
    "id", "signal_type", "title", "url", "source_name", "snippet", "published_at", "captured_at",
    "supports_risk", "snapshot_url",
}  # fmt: skip


@pytest.fixture
def world(db, tenant, other_tenant):
    """Two colleges. Alpha has three companies; Beta has one that must never leak."""
    acme = add_company(
        db,
        tenant,
        "Acme Corp",
        domain="acme.com",
        careers_url="https://acme.com/careers",
        status="prepare_backup",
        status_reason="2 independent sources, 1 strong signal(s) (evidence: a, b)",
        status_updated_at=datetime(2026, 12, 30, tzinfo=UTC),
    )
    add_offer(db, acme, 12, FUTURE + timedelta(days=10))
    add_offer(db, acme, 3, PAST, role="Analyst")
    globex = add_company(db, tenant, "Globex", status="ask_hr")
    add_offer(db, globex, 5, FUTURE)
    initech = add_company(db, tenant, "Initech", status="no_warning_signs")
    add_offer(db, initech, 40, FUTURE + timedelta(days=30))
    add_company(db, tenant, "Hooli")  # not_enough_info, no offers

    open_alert = add_alert(db, acme)
    add_alert(db, acme, "investigating", summary=None)
    add_alert(db, globex, "email_sent")
    with_snapshot = add_evidence(db, acme, alert=open_alert, snapshot_key="snapshots/acme/1.md")
    add_evidence(
        db,
        acme,
        "https://acme.com/blog/hiring",
        signal_type="company_statement",
        supports_risk=False,
        captured_at=datetime.now(UTC) - timedelta(days=2),
    )
    add_backup_lead(db, open_alert)

    beta_co = add_company(db, other_tenant, "Acme Corp", status="prepare_backup")
    beta_offer = add_offer(db, beta_co, 500, FUTURE - timedelta(days=60))
    beta_alert = add_alert(db, beta_co)
    add_evidence(db, beta_co, alert=beta_alert)
    return {
        "acme": acme,
        "globex": globex,
        "open_alert": open_alert,
        "evidence": with_snapshot,
        "beta_co": beta_co,
        "beta_alert": beta_alert,
        "beta_offer": beta_offer,
    }


def test_dashboard_summary(client, tenant, other_tenant, world):
    res = client.get(f"{API}/dashboard/summary", headers=tenant.headers)
    assert res.status_code == 200
    assert res.json() == {
        "counts": {
            "no_warning_signs": 1,
            "ask_hr": 1,
            "prepare_backup": 1,
            "not_enough_info": 1,
        },
        "students_at_risk": 20,  # Acme 12 + 3, Globex 5
        "open_alerts": 1,
        "next_joining_date": FUTURE.isoformat(),
    }
    beta = client.get(f"{API}/dashboard/summary", headers=other_tenant.headers).json()
    assert beta["counts"]["prepare_backup"] == 1
    assert beta["students_at_risk"] == 500
    assert beta["next_joining_date"] == (FUTURE - timedelta(days=60)).isoformat()


def test_dashboard_summary_for_an_empty_college(client, tenant):
    assert client.get(f"{API}/dashboard/summary", headers=tenant.headers).json() == {
        "counts": {"no_warning_signs": 0, "ask_hr": 0, "prepare_backup": 0, "not_enough_info": 0},
        "students_at_risk": 0,
        "open_alerts": 0,
        "next_joining_date": None,
    }


def test_list_companies(client, tenant, world):
    res = client.get(f"{API}/companies", headers=tenant.headers)
    assert res.status_code == 200
    rows = res.json()
    assert [r["name"] for r in rows] == ["Acme Corp", "Globex", "Hooli", "Initech"]
    assert all(set(r) == COMPANY_SUMMARY_KEYS for r in rows)
    acme = rows[0]
    assert acme["id"] == world["acme"].id
    assert acme["domain"] == "acme.com"
    assert acme["status"] == "prepare_backup"
    assert acme["status_reason"].startswith("2 independent sources")
    assert acme["status_updated_at"] in ("2026-12-30T00:00:00Z", "2026-12-30T00:00:00+00:00")
    assert acme["students_total"] == 15
    assert acme["next_joining_date"] == (FUTURE + timedelta(days=10)).isoformat()
    assert acme["open_alerts"] == 1
    hooli = rows[2]
    assert (hooli["students_total"], hooli["next_joining_date"], hooli["open_alerts"]) == (
        0,
        None,
        0,
    )


def test_list_companies_filters_by_status(client, tenant, world):
    res = client.get(f"{API}/companies", params={"status": "ask_hr"}, headers=tenant.headers)
    assert [r["name"] for r in res.json()] == ["Globex"]
    bad = client.get(f"{API}/companies", params={"status": "red"}, headers=tenant.headers)
    assert bad.status_code == 422


def test_company_detail(client, tenant, world):
    res = client.get(f"{API}/companies/{world['acme'].id}", headers=tenant.headers)
    assert res.status_code == 200
    body = res.json()
    assert set(body) == COMPANY_SUMMARY_KEYS | {"careers_url", "offers", "evidence", "alerts"}
    assert body["careers_url"] == "https://acme.com/careers"
    assert body["students_total"] == 15
    assert [(o["role"], o["student_count"]) for o in body["offers"]] == [
        ("Analyst", 3),
        ("SDE", 12),
    ]
    assert body["offers"][0]["joining_date"] == PAST.isoformat()
    newest, older = body["evidence"]
    assert set(newest) == EVIDENCE_KEYS
    assert newest["id"] == world["evidence"].id
    assert newest["snapshot_url"] == "https://storage.test/snapshots/acme/1.md"
    assert newest["signal_type"] == "layoffs" and newest["supports_risk"] is True
    assert older["snapshot_url"] is None and older["supports_risk"] is False
    assert len(body["alerts"]) == 2
    assert all(set(a) == ALERT_SUMMARY_KEYS for a in body["alerts"])
    assert {a["state"] for a in body["alerts"]} == {"awaiting_review", "investigating"}


def test_list_alerts(client, tenant, world):
    res = client.get(f"{API}/alerts", headers=tenant.headers)
    assert res.status_code == 200
    rows = res.json()
    assert len(rows) == 3
    assert all(set(r) == ALERT_SUMMARY_KEYS for r in rows)
    assert {r["company_name"] for r in rows} == {"Acme Corp", "Globex"}
    assert world["beta_alert"].id not in {r["id"] for r in rows}

    filtered = client.get(
        f"{API}/alerts", params={"state": "awaiting_review"}, headers=tenant.headers
    ).json()
    assert [r["id"] for r in filtered] == [world["open_alert"].id]
    bad = client.get(f"{API}/alerts", params={"state": "open"}, headers=tenant.headers)
    assert bad.status_code == 422


def test_alert_detail(client, tenant, world):
    res = client.get(f"{API}/alerts/{world['open_alert'].id}", headers=tenant.headers)
    assert res.status_code == 200
    body = res.json()
    assert set(body) == ALERT_SUMMARY_KEYS | {
        "what_changed", "counter_arguments", "evidence", "email_to", "email_subject",
        "email_body", "backup_leads",
        "decision_pending",
        "error",
    }  # fmt: skip
    assert body["company_name"] == "Acme Corp"
    assert body["state"] == "awaiting_review"
    assert body["proposed_status"] == "prepare_backup"
    assert body["students_affected"] == 10
    assert body["counter_arguments"] == ["The layoffs are in another business unit."]
    assert body["email_to"] == "hr@acme.test"
    assert [e["id"] for e in body["evidence"]] == [world["evidence"].id]
    assert body["evidence"][0]["snapshot_url"] == "https://storage.test/snapshots/acme/1.md"
    assert body["backup_leads"] == [
        {
            "company_name": "Globex",
            "role": "Graduate Engineer",
            "url": "https://globex.test/careers",
            "note": "Hiring for the same role.",
        }
    ]


def test_investigate_enqueues_a_manual_job(client, tenant, world, queue):
    company_id = world["globex"].id
    res = client.post(f"{API}/companies/{company_id}/investigate", headers=tenant.headers)
    assert res.status_code == 202
    today = datetime.now(UTC).date().isoformat()
    key = f"investigate:{company_id}:manual:{today}"
    assert res.json() == {"job": "accepted", "type": "investigate", "idempotency_key": key}
    [received] = queue.receive(max_jobs=5)
    assert received.job.type == JobType.INVESTIGATE
    assert received.job.idempotency_key == key
    assert received.job.payload == {
        "company_id": company_id,
        "change_event_id": None,
        "reason": "manual",
    }


ROUTES = [
    ("get", "/auth/me", None),
    ("get", "/dashboard/summary", None),
    ("get", "/companies", None),
    ("get", "/companies/{company}", None),
    ("post", "/companies/{company}/investigate", None),
    ("get", "/alerts", None),
    ("get", "/alerts/{alert}", None),
    ("post", "/alerts/{alert}/decision", {"decision": "approve"}),
    ("post", "/alerts/{alert}/dismiss", {"note": "n"}),
    ("post", "/offers/{offer}/outcome", {"outcome": "honoured"}),
]


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_every_route_needs_a_token(client, world, method, path, body):
    url = API + path.format(
        company=world["beta_co"].id, alert=world["beta_alert"].id, offer=world["beta_offer"].id
    )
    assert client.request(method, url, json=body).status_code == 401


@pytest.mark.parametrize(("method", "path", "body"), [r for r in ROUTES if "{" in r[1]])
def test_another_colleges_rows_are_404(client, tenant, world, queue, db, method, path, body):
    """Alpha's officer asks for Beta's company, alert and offer by id."""
    url = API + path.format(
        company=world["beta_co"].id, alert=world["beta_alert"].id, offer=world["beta_offer"].id
    )
    res = client.request(method, url, json=body, headers=tenant.headers)
    assert res.status_code == 404
    assert len(queue) == 0
    db.refresh(world["beta_alert"])
    db.refresh(world["beta_offer"])
    assert world["beta_alert"].state == "awaiting_review"
    assert world["beta_alert"].decided_by is None
    assert world["beta_offer"].outcome is None


def test_lists_never_include_another_colleges_rows(client, other_tenant, world):
    companies = client.get(f"{API}/companies", headers=other_tenant.headers).json()
    assert [c["id"] for c in companies] == [world["beta_co"].id]
    assert companies[0]["students_total"] == 500
    alerts = client.get(f"{API}/alerts", headers=other_tenant.headers).json()
    assert [a["id"] for a in alerts] == [world["beta_alert"].id]
    detail = client.get(f"{API}/companies/{world['beta_co'].id}", headers=other_tenant.headers)
    assert detail.status_code == 200
    assert len(detail.json()["evidence"]) == 1


def test_second_manual_check_on_the_same_day_queues_nothing(client, tenant, db, world, queue):
    company = db.scalars(select(Company).where(Company.college_id == tenant.college.id)).first()
    url = f"{API}/companies/{company.id}/investigate"
    assert client.post(url, headers=tenant.headers).status_code == 202
    [first] = queue.receive(max_jobs=5)
    # The worker has picked the job up and created its alert.
    db.add(
        Alert(
            college_id=company.college_id,
            company_id=company.id,
            idempotency_key=first.job.idempotency_key,
        )
    )
    db.commit()
    again = client.post(url, headers=tenant.headers)
    assert again.status_code == 202
    assert again.json()["idempotency_key"] == first.job.idempotency_key
    assert queue.receive(max_jobs=5) == []


def test_manual_check_queues_again_when_todays_check_failed(client, tenant, db, world, queue):
    company = db.scalars(select(Company).where(Company.college_id == tenant.college.id)).first()
    url = f"{API}/companies/{company.id}/investigate"
    assert client.post(url, headers=tenant.headers).status_code == 202
    [first] = queue.receive(max_jobs=5)
    alert = Alert(
        college_id=company.college_id,
        company_id=company.id,
        idempotency_key=first.job.idempotency_key,
        state="failed",
        error="The model provider was unavailable.",
    )
    db.add(alert)
    db.commit()

    # "Check now" is the retry: the same job goes out again for the worker to re-run.
    assert client.post(url, headers=tenant.headers).status_code == 202
    [retry] = queue.receive(max_jobs=5)
    assert retry.job.idempotency_key == first.job.idempotency_key
    # `retry_failed` is what makes the worker run a failed alert again.
    assert retry.job.payload == first.job.payload | {"retry_failed": True, "retry_thread": None}
    assert "retry_failed" not in first.job.payload

    # Once the retry is under way, further clicks queue nothing, as before.
    alert.state = "investigating"
    db.commit()
    assert client.post(url, headers=tenant.headers).status_code == 202
    assert queue.receive(max_jobs=5) == []

    # A failure after an officer's decision is not restarted by the worker, so not queued.
    alert.state, alert.decided_by = "failed", tenant.officer.id
    db.commit()
    assert client.post(url, headers=tenant.headers).status_code == 202
    assert queue.receive(max_jobs=5) == []
