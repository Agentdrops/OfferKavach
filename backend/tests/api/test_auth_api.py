from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt

from offerkavach.auth import passwords
from offerkavach.auth.passwords import hash_password, verify_password
from offerkavach.auth.tokens import create_access_token
from offerkavach.config import get_settings
from tests.conftest import API, TEST_PASSWORD


def test_password_hash_roundtrip():
    hashed = hash_password("s3cret-pass")
    assert hashed.startswith("$argon2id$")
    assert verify_password("s3cret-pass", hashed)
    assert not verify_password("wrong", hashed)
    assert not verify_password("s3cret-pass", "not-a-hash")


def test_unknown_account_still_runs_one_verification(monkeypatch):
    calls = []
    real = passwords._hasher.verify

    def spy(hashed, password):
        calls.append(hashed)
        return real(hashed, password)

    monkeypatch.setattr(passwords, "_hasher", type("H", (), {"verify": staticmethod(spy)})())
    assert verify_password("anything", None) is False
    assert calls == [passwords._DUMMY_HASH]


def test_dummy_password_never_logs_in_an_unknown_account():
    assert verify_password("offer-dummy-password-never-matches", None) is False


def test_login_returns_token_and_officer(client, tenant):
    res = client.post(
        f"{API}/auth/login", json={"email": " Officer@Alpha.test ", "password": TEST_PASSWORD}
    )
    assert res.status_code == 200
    body = res.json()
    assert body["token_type"] == "bearer"
    assert body["officer"] == {
        "id": tenant.officer.id,
        "email": "officer@alpha.test",
        "name": "Alpha College officer",
        "college_id": tenant.college.id,
        "college_name": "Alpha College",
    }
    me = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json() == {"officer": body["officer"]}


def test_login_failures_look_the_same(client, tenant):
    wrong = client.post(
        f"{API}/auth/login", json={"email": "officer@alpha.test", "password": "nope"}
    )
    unknown = client.post(
        f"{API}/auth/login", json={"email": "nobody@alpha.test", "password": TEST_PASSWORD}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_me_requires_a_valid_token(client, tenant):
    assert client.get(f"{API}/auth/me").status_code == 401
    assert client.get(f"{API}/auth/me", headers={"Authorization": "Bearer junk"}).status_code == 401

    settings = get_settings()
    expired = create_access_token(
        tenant.officer.id, now=datetime.now(UTC) - timedelta(minutes=settings.jwt_ttl_minutes + 5)
    )
    res = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert res.status_code == 401
    assert res.headers["www-authenticate"] == "Bearer"

    forged = jwt.encode(
        {"sub": tenant.officer.id, "exp": datetime.now(UTC) + timedelta(hours=1)},
        "another-secret-that-is-also-long-enough",
        algorithm="HS256",
    )
    res = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert res.status_code == 401

    unsigned = jwt.encode({"sub": tenant.officer.id}, "", algorithm="none")
    res = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {unsigned}"})
    assert res.status_code == 401


def test_token_for_a_deleted_officer_is_rejected(client, tenant, db):
    db.delete(tenant.officer)
    db.commit()
    assert client.get(f"{API}/auth/me", headers=tenant.headers).status_code == 401
