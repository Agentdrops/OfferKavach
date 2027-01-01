from __future__ import annotations

import io
from datetime import UTC, date, datetime

import pytest
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from offerkavach.contracts.domain import JobType
from offerkavach.db.models import Company, Offer
from offerkavach.queue.factory import get_queue
from tests.conftest import API
from tests.services.test_sheet_import_service import csv_bytes, xlsx_bytes


def upload(client, tenant, data: bytes, filename: str = "offers.csv"):
    return client.post(
        f"{API}/offers/upload", files={"file": (filename, data)}, headers=tenant.headers
    )


def test_upload_requires_auth(client):
    res = client.post(f"{API}/offers/upload", files={"file": ("offers.csv", b"x")})
    assert res.status_code == 401


def test_upload_creates_companies_and_offers_and_enqueues_sync(client, tenant, db, queue):
    data = csv_bytes(
        "Acme Corp,SDE,12,2027-06-15,acme.com,https://acme.com/careers",
        "ACME corp,Analyst,3,01/07/2027,,",
        "Globex,SDE,oops,2027-06-15,,",
        "Globex,SDE,4,2027-06-15,,",
    )
    res = upload(client, tenant, data)
    assert res.status_code == 200
    body = res.json()
    assert body["companies_created"] == 2
    assert body["offers_created"] == 3
    assert body["rows_skipped"] == 1
    assert [e["row"] for e in body["errors"]] == [4]
    assert set(body) == {
        "companies_created",
        "offers_created",
        "offers_updated",
        "rows_skipped",
        "errors",
    }

    companies = db.scalars(select(Company).order_by(Company.name)).all()
    assert [(c.name, c.name_key, c.college_id) for c in companies] == [
        ("Acme Corp", "acme corp", tenant.college.id),
        ("Globex", "globex", tenant.college.id),
    ]
    assert companies[0].domain == "acme.com"
    assert companies[0].status == "not_enough_info"
    offers = db.scalars(select(Offer).order_by(Offer.joining_date, Offer.role)).all()
    assert [(o.role, o.student_count, o.joining_date, o.season) for o in offers] == [
        ("SDE", 12, date(2027, 6, 15), "2026-27"),
        ("SDE", 4, date(2027, 6, 15), "2026-27"),
        ("Analyst", 3, date(2027, 7, 1), "2027-28"),
    ]
    assert all(o.college_id == tenant.college.id for o in offers)

    [received] = queue.receive(max_jobs=5)
    today = datetime.now(UTC).date().isoformat()
    assert received.job.type == JobType.SYNC_MONITORS
    assert received.job.payload == {"college_id": tenant.college.id}
    assert received.job.idempotency_key == f"sync_monitors:{tenant.college.id}:{today}"


def test_reupload_updates_counts_without_duplicates(client, tenant, db):
    first = upload(client, tenant, csv_bytes("Acme Corp,SDE,12,2027-06-15,,"))
    assert first.json()["offers_created"] == 1
    again = upload(
        client,
        tenant,
        csv_bytes("  acme   CORP ,sde,20,15/06/2027,acme.com,", "Acme Corp,QA,2,2027-06-15,,"),
    )
    assert again.status_code == 200
    assert again.json() == {
        "companies_created": 0,
        "offers_created": 1,
        "offers_updated": 1,
        "rows_skipped": 0,
        "errors": [],
    }
    assert len(db.scalars(select(Company)).all()) == 1
    offers = db.scalars(select(Offer).order_by(Offer.role)).all()
    assert [(o.role, o.student_count) for o in offers] == [("QA", 2), ("SDE", 20)]
    assert db.scalars(select(Company)).one().domain == "acme.com"


def test_same_company_name_in_two_colleges_stays_separate(client, tenant, other_tenant, db):
    line = csv_bytes("Acme Corp,SDE,12,2027-06-15,,")
    assert upload(client, tenant, line).json()["companies_created"] == 1
    assert upload(client, other_tenant, line).json()["companies_created"] == 1
    companies = db.scalars(select(Company)).all()
    assert {c.college_id for c in companies} == {tenant.college.id, other_tenant.college.id}
    assert len(db.scalars(select(Offer)).all()) == 2


def test_upload_xlsx(client, tenant, db):
    data = xlsx_bytes(
        [
            ["Company", "Role", "Students", "Joining_Date"],
            ["Acme Corp", "SDE", 12, datetime(2027, 6, 15)],
        ]
    )
    res = upload(client, tenant, data, "offers.xlsx")
    assert res.status_code == 200
    assert res.json()["offers_created"] == 1
    assert db.scalars(select(Offer)).one().joining_date == date(2027, 6, 15)


def test_student_name_column_is_rejected_and_nothing_is_stored(client, tenant, db, queue):
    data = csv_bytes(
        "Acme,SDE,1,2027-06-15,Asha Rao",
        header="company,role,students,joining_date,Student Name\n",
    )
    res = upload(client, tenant, data)
    assert res.status_code == 400
    assert "Student names and contact details are not accepted" in res.json()["detail"]
    assert db.scalars(select(Company)).all() == []
    assert len(queue) == 0


def test_missing_column_and_wrong_type_are_rejected(client, tenant):
    res = upload(client, tenant, b"company,role,students\nAcme,SDE,1\n")
    assert res.status_code == 400
    assert "joining_date" in res.json()["detail"]
    assert upload(client, tenant, b"x", "offers.pdf").status_code == 400
    assert client.post(f"{API}/offers/upload", headers=tenant.headers).status_code == 422


def test_file_with_only_bad_rows_enqueues_nothing(client, tenant, queue):
    res = upload(client, tenant, csv_bytes("Acme,SDE,1,someday,,"))
    assert res.status_code == 200
    assert res.json()["rows_skipped"] == 1
    assert len(queue) == 0


def test_oversized_upload_is_rejected(client, tenant):
    res = upload(client, tenant, b"a" * (5 * 1024 * 1024 + 1))
    assert res.status_code == 413


def _offer(db, tenant) -> Offer:
    company = Company(college_id=tenant.college.id, name="Acme", name_key="acme")
    db.add(company)
    db.flush()
    offer = Offer(
        college_id=tenant.college.id,
        company_id=company.id,
        role="SDE",
        student_count=5,
        joining_date=date(2027, 6, 15),
        season="2026-27",
    )
    db.add(offer)
    db.commit()
    return offer


def test_record_outcome(client, tenant, db):
    offer = _offer(db, tenant)
    res = client.post(
        f"{API}/offers/{offer.id}/outcome",
        json={"outcome": "delayed", "note": "Pushed to September"},
        headers=tenant.headers,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["outcome"] == "delayed"
    assert body["outcome_note"] == "Pushed to September"
    assert body["outcome_recorded_at"].endswith(("Z", "+00:00"))
    assert set(body) == {
        "id", "company_id", "role", "student_count", "joining_date", "season", "outcome",
        "outcome_note", "outcome_recorded_at",
    }  # fmt: skip
    db.refresh(offer)
    assert offer.outcome == "delayed" and offer.outcome_recorded_at is not None


def test_outcome_validation_and_isolation(client, tenant, other_tenant, db):
    offer = _offer(db, tenant)
    url = f"{API}/offers/{offer.id}/outcome"
    assert client.post(url, json={"outcome": "vanished"}, headers=tenant.headers).status_code == 422
    assert client.post(url, json={"outcome": "cancelled"}).status_code == 401
    res = client.post(url, json={"outcome": "cancelled"}, headers=other_tenant.headers)
    assert res.status_code == 404
    db.refresh(offer)
    assert offer.outcome is None
    missing = client.post(
        f"{API}/offers/nope/outcome", json={"outcome": "cancelled"}, headers=tenant.headers
    )
    assert missing.status_code == 404


def test_hr_email_column_is_saved_on_the_company_and_bad_ones_are_row_errors(client, tenant, db):
    data = (
        b"company,role,students,joining_date,hr_email\n"
        b"Acme Corp,Engineer,5,2027-07-01,campus@acme.example\n"
        b"Globex,Analyst,3,2027-07-01,not-an-address\n"
    )
    res = upload(client, tenant, data)
    assert res.status_code == 200
    body = res.json()
    assert body["companies_created"] == 1
    assert [e["row"] for e in body["errors"]] == [3]
    assert "hr_email" in body["errors"][0]["message"]
    [company] = db.scalars(select(Company)).all()
    assert company.hr_email == "campus@acme.example"


class BrokenQueue:
    def enqueue(self, job):
        raise RuntimeError("queue is down")


def test_uploaded_sheet_is_kept_but_a_rejected_one_is_not(client, tenant, storage):
    assert upload(client, tenant, csv_bytes("Acme Corp,SDE,12,2027-06-15,,")).status_code == 200
    [key] = storage.objects
    assert key.startswith(f"uploads/{tenant.college.id}/") and key.endswith(".csv")

    bad = b"company,role,students,joining_date,student name\nAcme,SDE,1,2027-06-15,Asha\n"
    assert upload(client, tenant, bad).status_code == 400
    assert len(storage.objects) == 1


def test_workbook_holding_more_than_the_offer_sheet_is_rejected_and_not_kept(
    client, tenant, db, queue, storage
):
    rows = [["company", "role", "students", "joining_date"], ["Acme", "SDE", 2, "2027-06-15"]]

    second_sheet = Workbook()
    for row in rows:
        second_sheet.active.append(row)
    second_sheet.create_sheet("Students").append(["Asha Rao", "asha@example.test"])

    far_column = Workbook()
    for row in rows:
        far_column.active.append(row)
    far_column.active.cell(row=2, column=150, value="Asha Rao")

    for workbook, reason in ((second_sheet, "more than one sheet"), (far_column, "Cell ET2")):
        buffer = io.BytesIO()
        workbook.save(buffer)
        res = upload(client, tenant, buffer.getvalue(), "offers.xlsx")
        assert res.status_code == 400
        assert reason in res.json()["detail"]
    assert storage.objects == {}
    assert db.scalars(select(Company)).all() == []
    assert len(queue) == 0


def test_accepted_file_with_no_importable_row_is_not_kept(client, tenant, db, queue, storage):
    res = upload(client, tenant, csv_bytes("Acme,SDE,1,someday,,"))
    assert res.status_code == 200
    assert res.json()["rows_skipped"] == 1 and res.json()["offers_created"] == 0
    assert storage.objects == {}
    assert db.scalars(select(Company)).all() == []
    assert len(queue) == 0


def test_upload_says_so_when_monitoring_cannot_be_queued_and_a_retry_recovers(
    client, tenant, db, queue
):
    data = csv_bytes("Acme Corp,SDE,12,2027-06-15,,")
    client.app.dependency_overrides[get_queue] = lambda: BrokenQueue()
    res = upload(client, tenant, data)
    assert res.status_code == 503
    assert "saved" in res.json()["detail"]
    assert len(db.scalars(select(Offer)).all()) == 1

    client.app.dependency_overrides[get_queue] = lambda: queue
    assert upload(client, tenant, data).status_code == 200
    assert len(db.scalars(select(Offer)).all()) == 1
    assert [r.job.type for r in queue.receive(max_jobs=5)] == [JobType.SYNC_MONITORS]


def test_offer_identity_is_enforced_by_the_database(db, tenant):
    company = Company(college_id=tenant.college.id, name="Acme", name_key="acme")
    db.add(company)
    db.flush()
    for role in ("SDE", " sde "):
        db.add(
            Offer(
                college_id=tenant.college.id,
                company_id=company.id,
                role=role,
                student_count=1,
                joining_date=date(2027, 6, 15),
                season="2026-27",
            )
        )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


@pytest.mark.parametrize("header", ["student roll no", "Student Phone Number", "candidate email"])
def test_student_identity_columns_are_rejected_even_with_count_words(client, tenant, header):
    data = f"company,role,students,joining_date,{header}\nAcme,SDE,1,2027-06-15,x\n".encode()
    assert upload(client, tenant, data).status_code == 400
