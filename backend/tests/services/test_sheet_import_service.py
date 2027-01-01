from __future__ import annotations

import io
from datetime import date, datetime

import pytest
from openpyxl import Workbook

from offerkavach.services import sheet_import
from offerkavach.services.sheet_import import SheetError, name_key, parse_sheet, season_for

HEADER = "company,role,students,joining_date,domain,careers_url\n"


def csv_bytes(*lines: str, header: str = HEADER) -> bytes:
    return (header + "\n".join(lines) + "\n").encode()


def xlsx_bytes(rows: list[list[object]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("joining", "season"),
    [
        (date(2027, 6, 15), "2026-27"),
        (date(2027, 6, 30), "2026-27"),
        (date(2027, 7, 1), "2027-28"),
        (date(2027, 1, 10), "2026-27"),
        (date(2026, 12, 1), "2026-27"),
        (date(2100, 3, 1), "2099-00"),
    ],
)
def test_season_for(joining, season):
    assert season_for(joining) == season


def test_name_key_collapses_case_and_spaces():
    assert name_key("  Acme   Corp ") == name_key("acme corp") == "acme corp"


def test_parses_csv_with_both_date_formats_and_mixed_case_headers():
    data = csv_bytes(
        "Acme Corp,SDE,12,2027-06-15,https://www.Acme.com/about,acme.com/careers",
        "Globex, Analyst ,3,01/07/2027,,",
        header="\ufeffCompany, ROLE ,Students,Joining_Date,Domain,Careers_URL,Notes\n",
    )
    parsed = parse_sheet("Offers.CSV", data)
    assert parsed.errors == []
    first, second = parsed.rows
    assert (first.row, first.company, first.role, first.students) == (2, "Acme Corp", "SDE", 12)
    assert first.joining_date == date(2027, 6, 15)
    assert first.domain == "acme.com"
    assert first.careers_url == "https://acme.com/careers"
    assert (second.role, second.joining_date) == ("Analyst", date(2027, 7, 1))
    assert second.domain is None and second.careers_url is None


def test_row_errors_do_not_stop_the_file():
    data = csv_bytes(
        "Acme,SDE,12,2027-06-15,,",
        "Globex,SDE,five,2027-06-15,,",
        "Initech,SDE,4,15-06-2027,,",
        ",SDE,4,2027-06-15,,",
        "Umbrella,,0,31/02/2027,not a domain,ftp://x.test",
        "",
        "Hooli,SDE,2.5,2027-06-15,,",
        "Stark,SDE,7,2027-06-15,,",
    )
    parsed = parse_sheet("offers.csv", data)
    assert [r.company for r in parsed.rows] == ["Acme", "Stark"]
    errors = {e.row: e.message for e in parsed.errors}
    assert set(errors) == {3, 4, 5, 6, 8}
    assert "whole number" in errors[3]
    assert "joining_date must be YYYY-MM-DD or DD/MM/YYYY" in errors[4]
    assert errors[5] == "company is required"
    for expected in ("role is required", "students", "joining_date", "domain", "careers_url"):
        assert expected in errors[6]
    assert "whole number" in errors[8]


def test_duplicate_rows_in_one_file_are_reported():
    data = csv_bytes(
        "Acme Corp,SDE,12,2027-06-15,,",
        "acme  corp,sde,9,15/06/2027,,",
        "Acme Corp,SDE,5,2027-07-15,,",
    )
    parsed = parse_sheet("offers.csv", data)
    assert [(r.row, r.students) for r in parsed.rows] == [(2, 12), (4, 5)]
    assert [(e.row, e.message) for e in parsed.errors] == [(3, "duplicate of row 2")]


def test_missing_required_column_rejects_the_file():
    with pytest.raises(SheetError, match="Missing required column.*students, joining_date"):
        parse_sheet("offers.csv", b"company,role\nAcme,SDE\n")


@pytest.mark.parametrize(
    "column",
    ["Student Name", "student_names", "Name", "Email", "student email", "E-mail ID", "Roll No",
     "Phone", "Candidate", "Student"],
)  # fmt: skip
def test_student_detail_columns_reject_the_file(column):
    data = csv_bytes(
        "Acme,SDE,12,2027-06-15,x", header=f"company,role,students,joining_date,{column}\n"
    )
    with pytest.raises(SheetError, match="student details") as info:
        parse_sheet("offers.csv", data)
    assert column in str(info.value)


@pytest.mark.parametrize(
    "column", ["Company Name", "Recruiter contact", "Student count", "CTC", "Job name"]
)
def test_recruiter_and_count_columns_are_ignored(column):
    data = csv_bytes(
        "Acme,SDE,12,2027-06-15,x", header=f"company,role,students,joining_date,{column}\n"
    )
    assert len(parse_sheet("offers.csv", data).rows) == 1


@pytest.mark.parametrize(
    ("filename", "data", "message"),
    [
        ("offers.pdf", b"%PDF", "Upload a .csv or .xlsx file"),
        ("offers.xls", b"\xd0\xcf", "Upload a .csv or .xlsx file"),
        ("offers.csv", b"", "empty"),
        ("offers.csv", b"\n\n , ,\n", "empty"),
        ("offers.xlsx", b"not a zip", "not a valid .xlsx"),
        ("offers.csv", b"company,role,students,joining_date,Company\n", "more than once"),
    ],
)
def test_unusable_files(filename, data, message):
    with pytest.raises(SheetError, match=message):
        parse_sheet(filename, data)


def test_header_only_file_has_no_rows():
    parsed = parse_sheet("offers.csv", HEADER.encode())
    assert parsed.rows == [] and parsed.errors == []


def test_parses_xlsx_with_native_dates_and_numbers():
    data = xlsx_bytes(
        [
            ["Company", "Role", "Students", "Joining_Date", "Domain"],
            ["Acme Corp", "SDE", 12, datetime(2027, 6, 15), "acme.com"],
            ["Globex", "Analyst", 3.0, "01/07/2027", None],
            [None, None, None, None, None],
            ["Initech", "QA", "lots", date(2027, 6, 1), None],
        ]
    )
    parsed = parse_sheet("offers.xlsx", data)
    assert [(r.company, r.students, r.joining_date) for r in parsed.rows] == [
        ("Acme Corp", 12, date(2027, 6, 15)),
        ("Globex", 3, date(2027, 7, 1)),
    ]
    assert [e.row for e in parsed.errors] == [5]


def test_xlsx_student_column_is_rejected():
    data = xlsx_bytes([["company", "role", "students", "joining_date", "Student Name"]])
    with pytest.raises(SheetError, match="student details"):
        parse_sheet("offers.xlsx", data)


def test_xlsx_blank_rows_do_not_hide_later_offers():
    rows = [["company", "role", "students", "joining_date"], ["Acme", "SDE", 2, "2027-06-15"]]
    rows += [[None, None, None, None]] * 50
    rows.append(["Globex", "QA", 3, "2027-06-15"])
    parsed = parse_sheet("offers.xlsx", xlsx_bytes(rows))
    assert [(r.company, r.row) for r in parsed.rows] == [("Acme", 2), ("Globex", 53)]


def test_xlsx_over_the_row_limit_is_refused_not_cut(monkeypatch):
    monkeypatch.setattr(sheet_import, "MAX_ROWS", 3)
    monkeypatch.setattr(sheet_import, "MAX_SCANNED_ROWS", 12)
    header = ["company", "role", "students", "joining_date"]
    # Blank rows between offers must not let a fifth offer slip past or be dropped silently.
    rows = [header]
    for n in range(4):
        rows += [[f"Co {n}", "SDE", 1, "2027-06-15"], [None] * 4]
    with pytest.raises(SheetError, match="more than 3 rows"):
        parse_sheet("offers.xlsx", xlsx_bytes(rows))


def test_xlsx_with_a_far_away_cell_does_not_expand_the_grid():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["company", "role", "students", "joining_date"])
    sheet.append(["Acme", "SDE", 2, "2027-06-15"])
    sheet["XFD2"] = "far away"  # makes the sheet claim 16,384 columns
    buffer = io.BytesIO()
    workbook.save(buffer)
    calls = []
    original = sheet_import._cell_text

    def counting(value):
        calls.append(1)
        return original(value)

    try:
        sheet_import._cell_text = counting
        parsed = parse_sheet("offers.xlsx", buffer.getvalue())
    finally:
        sheet_import._cell_text = original
    assert len(parsed.rows) == 1
    assert len(calls) < 1000  # bounded by MAX_COLUMNS, not by the claimed width


def test_xlsx_that_unpacks_too_large_is_refused(monkeypatch):
    monkeypatch.setattr(sheet_import, "MAX_UNPACKED_BYTES", 100)
    data = xlsx_bytes([["company", "role", "students", "joining_date"]])
    with pytest.raises(SheetError, match="too large"):
        parse_sheet("offers.xlsx", data)
