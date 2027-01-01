from __future__ import annotations

from offerkavach.services import views
from tests.api.seeding import add_alert, add_company, add_evidence
from tests.conftest import API


class PathOnlyStorage:
    """Like local storage: it has no web address for what it holds."""

    def url_for(self, key, *, expires_seconds=3600):
        return f"file:///data/{key}"


def test_copies_without_a_web_address_are_linked_through_the_api(tenant, db, storage):
    company = add_company(db, tenant)
    item = add_evidence(db, company, snapshot_key="evidence/a.md")
    assert views.evidence_out(item, storage).snapshot_url == "https://storage.test/evidence/a.md"
    local = views.evidence_out(item, PathOnlyStorage()).snapshot_url
    assert local == f"/api/v1/evidence/{item.id}/snapshot"


def test_saved_copy_is_served_as_plain_text_to_its_own_college(client, tenant, db, storage):
    company = add_company(db, tenant)
    item = add_evidence(db, company, snapshot_key="evidence/a.md")
    storage.put("evidence/a.md", b"<script>alert(1)</script> Acme cut 200 jobs")

    res = client.get(f"{API}/evidence/{item.id}/snapshot", headers=tenant.headers)
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/plain")
    assert res.headers["x-content-type-options"] == "nosniff"
    assert "Acme cut 200 jobs" in res.text


def test_saved_copy_is_hidden_from_other_colleges_and_signed_out(
    client, tenant, other_tenant, db, storage
):
    company = add_company(db, tenant)
    item = add_evidence(db, company, snapshot_key="evidence/a.md")
    storage.put("evidence/a.md", b"text")

    url = f"{API}/evidence/{item.id}/snapshot"
    assert client.get(url, headers=other_tenant.headers).status_code == 404
    assert client.get(url).status_code == 401


def test_missing_copy_is_404(client, tenant, db, storage):
    company = add_company(db, tenant)
    no_key = add_evidence(db, company)
    lost = add_evidence(db, company, url="https://news.example.com/b", snapshot_key="gone.md")
    for item in (no_key, lost):
        res = client.get(f"{API}/evidence/{item.id}/snapshot", headers=tenant.headers)
        assert res.status_code == 404


def test_alert_detail_reports_a_pending_decision(client, tenant, db, queue):
    company = add_company(db, tenant)
    alert = add_alert(db, company)
    url = f"{API}/alerts/{alert.id}"
    assert client.get(url, headers=tenant.headers).json()["decision_pending"] is False
    client.post(f"{url}/decision", json={"decision": "approve"}, headers=tenant.headers)
    body = client.get(url, headers=tenant.headers).json()
    assert body["decision_pending"] is True
    assert body["state"] == "awaiting_review"
