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


def test_change_password(client, tenant):
    url = f"{API}/auth/password"
    login = {"email": tenant.officer.email, "password": TEST_PASSWORD}

    wrong = client.post(
        url, json={"current_password": "nope", "new_password": "a-new-long-password"},
        headers=tenant.headers,
    )  # fmt: skip
    assert wrong.status_code == 401
    short = client.post(
        url, json={"current_password": TEST_PASSWORD, "new_password": "short"},
        headers=tenant.headers,
    )  # fmt: skip
    assert short.status_code == 422 and short.json()["detail"][0]["loc"][-1] == "new_password"
    same = client.post(
        url, json={"current_password": TEST_PASSWORD, "new_password": TEST_PASSWORD},
        headers=tenant.headers,
    )  # fmt: skip
    assert same.status_code == 422 and same.json()["detail"][0]["loc"][-1] == "new_password"
    assert client.post(url, json={}).status_code == 401  # signed out

    ok = client.post(
        url, json={"current_password": TEST_PASSWORD, "new_password": "a-new-long-password"},
        headers=tenant.headers,
    )  # fmt: skip
    # Answers like a login, so the session that made the change carries on with a new token.
    assert ok.status_code == 200
    body = ok.json()
    assert set(body) == {"access_token", "token_type", "officer"}
    assert body["token_type"] == "bearer"
    assert body["officer"]["id"] == tenant.officer.id
    fresh = {"Authorization": f"Bearer {body['access_token']}"}
    assert client.get(f"{API}/auth/me", headers=fresh).json() == {"officer": body["officer"]}

    assert client.post(f"{API}/auth/login", json=login).status_code == 401
    login["password"] = "a-new-long-password"
    again = client.post(f"{API}/auth/login", json=login)
    assert again.status_code == 200
    assert set(again.json()) == set(body)


def _change_password(client, headers, current=TEST_PASSWORD, new="a-new-long-password"):
    return client.post(
        f"{API}/auth/password",
        json={"current_password": current, "new_password": new},
        headers=headers,
    )


def test_password_change_ends_every_token_issued_before_it(client, tenant, db):
    # A second session, and a token from before versions existed (no `ver` claim), all issued
    # in the same second as the change: the check must not depend on the clock.
    now = datetime.now(UTC)
    other_session = create_access_token(tenant.officer.id, now=now)
    legacy = jwt.encode(
        {"sub": tenant.officer.id, "iat": now, "exp": now + timedelta(hours=1)},
        get_settings().jwt_secret,
        algorithm="HS256",
    )
    stale = [tenant.headers["Authorization"], f"Bearer {other_session}", f"Bearer {legacy}"]
    for value in stale:
        assert client.get(f"{API}/auth/me", headers={"Authorization": value}).status_code == 200

    changed = _change_password(client, tenant.headers)
    assert changed.status_code == 200
    for value in stale:
        assert client.get(f"{API}/auth/me", headers={"Authorization": value}).status_code == 401
    fresh = {"Authorization": f"Bearer {changed.json()['access_token']}"}
    assert client.get(f"{API}/auth/me", headers=fresh).status_code == 200

    # A token issued after the change, but stamped with an earlier time, is still good.
    db.refresh(tenant.officer)
    assert tenant.officer.token_version == 1
    backdated = create_access_token(tenant.officer.id, version=1, now=now - timedelta(minutes=5))
    res = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {backdated}"})
    assert res.status_code == 200

    # The old token cannot be used to change the password again.
    assert (
        _change_password(client, tenant.headers, "a-new-long-password", "x" * 12).status_code == 401
    )


def test_a_failed_password_change_signs_nobody_out(client, tenant, db):
    assert _change_password(client, tenant.headers, current="nope").status_code == 401
    assert _change_password(client, tenant.headers, new=TEST_PASSWORD).status_code == 422
    db.refresh(tenant.officer)
    assert tenant.officer.token_version == 0
    assert client.get(f"{API}/auth/me", headers=tenant.headers).status_code == 200


def test_token_with_a_malformed_version_is_rejected(client, tenant):
    now = datetime.now(UTC)
    for version in ("0", True, 1.5, None):
        token = jwt.encode(
            {"sub": tenant.officer.id, "ver": version, "exp": now + timedelta(hours=1)},
            get_settings().jwt_secret,
            algorithm="HS256",
        )
        res = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert res.status_code == 401, version
