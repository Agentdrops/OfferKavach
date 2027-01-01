from __future__ import annotations

import pytest
from sqlalchemy import func, select

from offerkavach.auth.passwords import verify_password
from offerkavach.db.models import College, Officer
from offerkavach.seed import seed_officer
from tests.conftest import API

ARGS = {
    "college": " Gamma  College ",
    "email": " Head@Gamma.test ",
    "name": "Asha Rao",
    "password": "a long enough password",
}


def test_seed_creates_college_and_officer_who_can_log_in(db, client):
    officer, created = seed_officer(db, **ARGS)
    db.commit()
    assert created
    assert officer.email == "head@gamma.test"
    assert officer.college.name == "Gamma College"
    assert verify_password(ARGS["password"], officer.password_hash)
    res = client.post(
        f"{API}/auth/login", json={"email": "head@gamma.test", "password": ARGS["password"]}
    )
    assert res.status_code == 200
    assert res.json()["officer"]["college_name"] == "Gamma College"


def test_seed_is_idempotent_on_email(db):
    first, _ = seed_officer(db, **ARGS)
    db.commit()
    again, created = seed_officer(
        db, **(ARGS | {"college": "Another College", "password": "a different password"})
    )
    db.commit()
    assert not created
    assert again.id == first.id
    assert verify_password(ARGS["password"], again.password_hash)
    assert len(db.scalars(select(Officer)).all()) == 1
    assert [c.name for c in db.scalars(select(College))] == ["Gamma College"]


def test_second_officer_joins_the_existing_college(db):
    first, _ = seed_officer(db, **ARGS)
    second, created = seed_officer(db, **(ARGS | {"email": "deputy@gamma.test"}))
    db.commit()
    assert created
    assert second.college_id == first.college_id
    assert len(db.scalars(select(College)).all()) == 1


@pytest.mark.parametrize(
    "bad", [{"password": "short"}, {"email": "no-at-sign"}, {"college": "  "}, {"name": ""}]
)
def test_seed_rejects_bad_input(db, bad):
    with pytest.raises(ValueError):
        seed_officer(db, **(ARGS | bad))
    assert db.scalars(select(Officer)).all() == []


def test_college_name_differing_only_in_case_or_spacing_is_the_same_college(db):
    first, _ = seed_officer(
        db, college="Acme Institute", email="a@x.example", name="A", password="long-password-1"
    )
    second, _ = seed_officer(
        db, college="  ACME   institute ", email="b@x.example", name="B", password="long-password-2"
    )
    assert first.college_id == second.college_id
    assert db.scalar(select(func.count()).select_from(College)) == 1


@pytest.mark.parametrize(
    "bad",
    [
        # 255 characters, but the lowercased key is 510: "İ" lowercases to two characters.
        {"college": "İ" * 255},
        {"college": "c" * 256},
        {"name": "n" * 256},
        {"email": "e" * 320 + "@x.example"},
    ],
)
def test_seed_rejects_values_that_would_not_fit_their_columns(db, bad):
    with pytest.raises(ValueError, match="at most"):
        seed_officer(db, **(ARGS | bad))
    assert db.scalars(select(College)).all() == []


def test_seed_accepts_a_college_name_of_exactly_the_column_size(db):
    officer, created = seed_officer(db, **(ARGS | {"college": "C" * 255}))
    assert created and officer.college.name_key == "c" * 255


def test_rerun_for_an_existing_officer_succeeds_whatever_the_other_arguments(db):
    first, _ = seed_officer(db, **ARGS)
    db.commit()
    again, created = seed_officer(db, **(ARGS | {"college": "C" * 300, "name": "N" * 300}))
    assert (again.id, created) == (first.id, False)
