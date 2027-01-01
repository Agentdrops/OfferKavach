from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime

import pytest
from openpyxl import Workbook

from offerkavach.db.models import text_key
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


def test_company_and_role_keys_follow_one_rule():
    for text in ("  Acme   Corp ", "SDE\tIntern", "İstanbul  Teknik", ""):
        assert name_key(text) == text_key(text)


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


OFFER_ROWS = [["company", "role", "students", "joining_date"], ["Acme", "SDE", 2, "2027-06-15"]]


def workbook_bytes(workbook: Workbook) -> bytes:
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def offers_workbook() -> Workbook:
    workbook = Workbook()
    for row in OFFER_ROWS:
        workbook.active.append(row)
    return workbook


def test_xlsx_with_a_filled_cell_beyond_the_column_bound_is_refused():
    # Column 101 onwards is never read as offers, so it must not be stored unexamined.
    for cell in ("CW1", "CW2", "XFD2"):
        workbook = offers_workbook()
        workbook.active[cell] = "Asha Rao"
        with pytest.raises(SheetError, match=f"Cell {cell} is outside the first 100 columns"):
            parse_sheet("offers.xlsx", workbook_bytes(workbook))


def test_xlsx_student_column_just_past_the_bound_cannot_slip_through():
    workbook = offers_workbook()
    sheet = workbook.active
    sheet.cell(row=1, column=101, value="Student Name")
    sheet.cell(row=2, column=101, value="Asha Rao")
    with pytest.raises(SheetError, match="outside the first 100 columns"):
        parse_sheet("offers.xlsx", workbook_bytes(workbook))
    # The last column inside the bound is read, and caught by the student-detail check.
    workbook = offers_workbook()
    workbook.active.cell(row=1, column=100, value="Student Name")
    with pytest.raises(SheetError, match="look like student details"):
        parse_sheet("offers.xlsx", workbook_bytes(workbook))


def _with_claimed_size(data: bytes, ref: str) -> bytes:
    """The same workbook with its first sheet declaring the given dimensions."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(out, "w") as target:
        for item in source.infolist():
            content = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                content, count = re.subn(
                    rb'<dimension ref="[^"]*"', f'<dimension ref="{ref}"'.encode(), content
                )
                assert count == 1
            target.writestr(item, content)
    return out.getvalue()


def test_xlsx_that_only_claims_a_huge_size_is_read_cheaply(monkeypatch):
    data = _with_claimed_size(workbook_bytes(offers_workbook()), "A1:XFD1048576")
    scanned = []
    original = sheet_import._is_filled

    def counting(cell):
        scanned.append(1)
        return original(cell)

    monkeypatch.setattr(sheet_import, "_is_filled", counting)
    parsed = parse_sheet("offers.xlsx", data)
    assert [(r.company, r.row) for r in parsed.rows] == [("Acme", 2)]
    assert len(scanned) < 100  # the cells that exist, not the 17 billion claimed


def test_xlsx_blank_cells_far_outside_the_offer_columns_are_bounded(monkeypatch):
    # Formatting alone out there is harmless in small amounts and refused in bulk.
    workbook = offers_workbook()
    workbook.active["XFD2"].number_format = "0.00"
    data = workbook_bytes(workbook)
    assert len(parse_sheet("offers.xlsx", data).rows) == 1
    monkeypatch.setattr(sheet_import, "MAX_STRAY_CELLS", 1000)
    with pytest.raises(SheetError, match="far outside the offer columns"):
        parse_sheet("offers.xlsx", data)


def test_xlsx_with_content_on_a_second_sheet_is_refused():
    workbook = offers_workbook()
    students = workbook.create_sheet("Students")
    students.append(["Student Name", "Phone"])
    students.append(["Asha Rao", "9999999999"])
    with pytest.raises(SheetError, match=r"more than one sheet \('Students'\)"):
        parse_sheet("offers.xlsx", workbook_bytes(workbook))

    # Wherever it sits on that sheet, and whether or not the sheet is hidden.
    workbook = offers_workbook()
    hidden = workbook.create_sheet("Notes")
    hidden.sheet_state = "hidden"
    hidden["ZZ900"] = "Asha Rao"
    with pytest.raises(SheetError, match="more than one sheet"):
        parse_sheet("offers.xlsx", workbook_bytes(workbook))


def test_xlsx_with_offers_only_on_a_later_sheet_is_refused_with_the_same_reason():
    workbook = Workbook()
    second = workbook.create_sheet("Offers")
    for row in OFFER_ROWS:
        second.append(row)
    with pytest.raises(SheetError, match="Only the first sheet is read"):
        parse_sheet("offers.xlsx", workbook_bytes(workbook))


def test_xlsx_with_blank_extra_sheets_is_accepted():
    workbook = offers_workbook()
    workbook.create_sheet("Sheet2")
    workbook.create_sheet("Sheet3")["B2"].number_format = "0.00"  # formatting, no content
    parsed = parse_sheet("offers.xlsx", workbook_bytes(workbook))
    assert [(r.company, r.row) for r in parsed.rows] == [("Acme", 2)]


def test_name_whose_key_outgrows_the_column_is_a_row_error():
    # 200 characters, but lowercasing "İ" gives two characters each: a 400-character key.
    long_name = "İ" * 200
    parsed = parse_sheet(
        "offers.csv",
        csv_bytes(f"{long_name},SDE,1,2027-06-15,,", f"Acme,{long_name},1,2027-06-15,,"),
    )
    assert parsed.rows == []
    assert [(e.row, e.message) for e in parsed.errors] == [
        (2, "company is longer than 255 characters"),
        (3, "role is longer than 255 characters"),
    ]


def test_xlsx_that_unpacks_too_large_is_refused(monkeypatch):
    monkeypatch.setattr(sheet_import, "MAX_UNPACKED_BYTES", 100)
    data = xlsx_bytes([["company", "role", "students", "joining_date"]])
    with pytest.raises(SheetError, match="too large"):
        parse_sheet("offers.xlsx", data)
