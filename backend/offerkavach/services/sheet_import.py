"""Offer sheet import: parse a .csv or .xlsx upload and store companies and offers.

The sheet holds head counts only. A column that looks like student names or contact details
rejects the whole file, so student data never reaches the database.

The upload is stored as it arrived, so everything in it has to be covered by that check. An
.xlsx is therefore refused when it holds anything the check does not read: a filled cell
beyond the first `MAX_COLUMNS` columns, or content on any sheet after the first.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from urllib.parse import urlparse

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from offerkavach.contracts.domain import EMAIL_ADDRESS
from offerkavach.db.models import Company, Offer, text_key

REQUIRED_COLUMNS = ("company", "role", "students", "joining_date")
OPTIONAL_COLUMNS = ("domain", "careers_url", "hr_email")
MAX_ROWS = 5000
# Limits on what an .xlsx may expand to, so a small upload cannot ask for a huge grid.
MAX_COLUMNS = 100
MAX_SCANNED_ROWS = MAX_ROWS * 4
MAX_UNPACKED_BYTES = 50 * 1024 * 1024
# Blank cells outside the offer grid (past MAX_COLUMNS, or on a later sheet) that a workbook
# may make the reader step over before it is refused. Ordinary sheets have none.
MAX_STRAY_CELLS = 1_000_000
# Size of the `name`, `name_key`, `role` and `role_key` columns.
MAX_TEXT_LENGTH = 255

# Header words that mark a per-student column.
_IDENTITY_WORDS = frozenset(
    {
        "name", "names", "email", "emails", "mail", "phone", "mobile", "contact", "roll",
        "rollno", "enrollment", "enrolment", "usn", "dob", "cgpa", "gender", "aadhaar", "aadhar",
    }
)  # fmt: skip
_PERSON_WORDS = frozenset({"student", "candidate", "candidates"})
# "student count" and the like are head counts, not student details.
_COUNT_WORDS = frozenset({"count", "total", "number", "no", "strength", "headcount"})
# Columns about the recruiter or the job, such as "company name" or "hr email", are ignored.
_RECRUITER_WORDS = frozenset(
    {"company", "hr", "recruiter", "employer", "organisation", "organization", "role", "job"}
)
_DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


class SheetError(Exception):
    """The file as a whole cannot be imported."""


@dataclass(frozen=True)
class OfferRow:
    row: int  # 1-based sheet row; the header is row 1
    company: str
    role: str
    students: int
    joining_date: date
    domain: str | None = None
    careers_url: str | None = None
    hr_email: str | None = None


@dataclass(frozen=True)
class RowError:
    row: int
    message: str


@dataclass
class ParsedSheet:
    rows: list[OfferRow] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)


@dataclass
class ImportResult:
    companies_created: int = 0
    offers_created: int = 0
    offers_updated: int = 0
    rows_skipped: int = 0
    errors: list[RowError] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.companies_created or self.offers_created or self.offers_updated)


# ---------- normalisation ----------


def name_key(name: str) -> str:
    """De-duplication key for a company name. The rules live in `db.models.text_key`."""
    return text_key(name)


def season_for(joining: date) -> str:
    """Academic year of a joining date. The year runs July to June: June 2027 is "2026-27"."""
    start = joining.year if joining.month >= 7 else joining.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def _header_key(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")


def _is_student_column(key: str) -> bool:
    if key == "students":
        return False
    words = set(key.split("_"))
    if words & _PERSON_WORDS:
        # "student roll no" is student data even though "no" also reads as a count word.
        if words & _IDENTITY_WORDS:
            return True
        return not words & _COUNT_WORDS
    return bool(words & _IDENTITY_WORDS) and not words & _RECRUITER_WORDS


def _cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _parse_students(value: object) -> int:
    text = _cell_text(value)
    if not text:
        raise ValueError("students is required")
    if not re.fullmatch(r"\d+", text):
        raise ValueError(f"students must be a whole number, got {text!r}")
    count = int(text)
    if not 1 <= count <= 100_000:
        raise ValueError("students must be between 1 and 100000")
    return count


def _parse_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _cell_text(value)
    if not text:
        raise ValueError("joining_date is required")
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return date.fromisoformat(text)
        if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", text):
            return datetime.strptime(text, "%d/%m/%Y").date()
    except ValueError:
        pass
    raise ValueError(f"joining_date must be YYYY-MM-DD or DD/MM/YYYY, got {text!r}")


def _parse_domain(value: object) -> str | None:
    text = _cell_text(value).lower()
    if not text:
        return None
    host = urlparse(text if "//" in text else f"//{text}").hostname or ""
    host = host.removeprefix("www.")
    if not _DOMAIN_RE.fullmatch(host):
        raise ValueError(f"domain is not valid, got {text!r}")
    return host


def _parse_hr_email(value: object) -> str | None:
    """The company's HR contact: the one address the product is allowed to hold."""
    text = _cell_text(value)
    if not text:
        return None
    if len(text) > 320 or not EMAIL_ADDRESS.fullmatch(text):
        raise ValueError(f"hr_email must be a single email address, got {text!r}")
    return text


def _parse_url(value: object) -> str | None:
    text = _cell_text(value)
    if not text:
        return None
    if "://" not in text:
        text = f"https://{text}"
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or "." not in parsed.hostname:
        raise ValueError(f"careers_url must be an http(s) link, got {text!r}")
    return text


# ---------- reading ----------


def _csv_rows(data: bytes) -> list[list[object]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    try:
        return [list(row) for row in csv.reader(io.StringIO(text, newline=""))]
    except csv.Error as exc:
        raise SheetError(f"The CSV file could not be read: {exc}") from exc


def _is_filled(cell: object) -> bool:
    return cell is not None and bool(str(cell).strip())


class _StrayCells:
    """Counts blank cells stepped over outside the offer grid and stops a workbook that is
    built to make that expensive."""

    def __init__(self) -> None:
        self.seen = 0

    def add(self, count: int) -> None:
        self.seen += count
        if self.seen > MAX_STRAY_CELLS:
            raise SheetError(
                "The workbook has formatting far outside the offer columns. Copy the offers "
                "into a new sheet and upload that."
            )


def _xlsx_rows(data: bytes) -> list[list[object]]:
    too_many = SheetError(f"The file has more than {MAX_ROWS} rows. Split it and upload in parts.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            unpacked = sum(item.file_size for item in archive.infolist())
        if unpacked > MAX_UNPACKED_BYTES:
            raise SheetError("The workbook is too large. Keep only the offer columns and rows.")
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        raise SheetError("The file is not a valid .xlsx workbook.") from exc
    try:
        sheets = workbook.worksheets
        if not sheets:
            raise SheetError("The workbook has no sheets.")
        sheet = sheets[0]
        # Forget the size the sheet claims for itself. Each row then comes back only as wide as
        # its own last cell, so a sheet that merely says it has 16,384 columns costs nothing,
        # while a cell that really is out there is seen.
        sheet.reset_dimensions()
        stray = _StrayCells()
        rows: list[list[object]] = []
        filled = 0
        # max_row bounds the scan whatever the sheet holds.
        for number, row in enumerate(
            sheet.iter_rows(values_only=True, max_row=MAX_SCANNED_ROWS + 1), start=1
        ):
            beyond = row[MAX_COLUMNS:]
            if beyond:
                # Columns past the bound are never read as offers, and so would be stored
                # without the student-detail check having seen them. Refuse, never cut.
                for offset, cell in enumerate(beyond, start=MAX_COLUMNS + 1):
                    if _is_filled(cell):
                        raise SheetError(
                            f"Cell {get_column_letter(offset)}{number} is outside the first "
                            f"{MAX_COLUMNS} columns. Keep only the offer columns and upload again."
                        )
                stray.add(len(beyond))
                row = row[:MAX_COLUMNS]
            # Blank rows are kept so row numbers match the sheet, but only filled rows count
            # toward the limit; going over is an error, never a silent cut.
            if any(_is_filled(cell) for cell in row):
                filled += 1
                if filled > MAX_ROWS + 1:
                    raise too_many
            rows.append(list(row))
        if len(rows) > MAX_SCANNED_ROWS:
            raise SheetError(
                "The sheet has too many blank rows between offers. Remove them and upload again."
            )
        # Only the first sheet is imported, but the whole workbook is kept. Content on another
        # sheet would be stored without ever being looked at, so it is not accepted. Blank
        # extra sheets, which some spreadsheet programs add to every new workbook, are fine.
        for other in sheets[1:]:
            other.reset_dimensions()
            for row in other.iter_rows(values_only=True):
                if any(_is_filled(cell) for cell in row):
                    raise SheetError(
                        f"The workbook has data on more than one sheet ({other.title!r}). Only "
                        "the first sheet is read. Remove the other sheets and upload again."
                    )
                stray.add(max(len(row), 1))
        return rows
    finally:
        workbook.close()


def parse_sheet(filename: str, data: bytes) -> ParsedSheet:
    """Read and validate an upload. Raises SheetError when the whole file is unusable."""
    lower = filename.lower()
    if lower.endswith(".csv"):
        raw = _csv_rows(data)
    elif lower.endswith(".xlsx"):
        raw = _xlsx_rows(data)
    else:
        raise SheetError("Upload a .csv or .xlsx file.")

    # Keep sheet row numbers; skip rows that are entirely blank.
    numbered = [
        (number, row)
        for number, row in enumerate(raw, start=1)
        if any(_cell_text(cell) for cell in row)
    ]
    if not numbered:
        raise SheetError("The file is empty.")
    if len(numbered) - 1 > MAX_ROWS:
        raise SheetError(f"The file has more than {MAX_ROWS} rows. Split it and upload in parts.")

    _, header_cells = numbered[0]
    headers = [_header_key(cell) for cell in header_cells]
    student_columns = [
        _cell_text(cell) for cell, key in zip(header_cells, headers, strict=True)
        if _is_student_column(key)
    ]  # fmt: skip
    if student_columns:
        raise SheetError(
            "This file has columns that look like student details: "
            + ", ".join(repr(c) for c in student_columns)
            + ". Student names and contact details are not accepted. Remove those columns and "
            "upload head counts only."
        )
    missing = [column for column in REQUIRED_COLUMNS if column not in headers]
    if missing:
        raise SheetError(
            "Missing required column(s): "
            + ", ".join(missing)
            + ". Expected: company, role, students, joining_date."
        )
    duplicated = sorted({h for h in (*REQUIRED_COLUMNS, *OPTIONAL_COLUMNS) if headers.count(h) > 1})
    if duplicated:
        raise SheetError("Column(s) appear more than once: " + ", ".join(duplicated) + ".")
    index = {h: headers.index(h) for h in (*REQUIRED_COLUMNS, *OPTIONAL_COLUMNS) if h in headers}

    parsed = ParsedSheet()
    seen: dict[tuple[str, str, date], int] = {}
    for number, cells in numbered[1:]:

        def cell(column: str, cells: list[object] = cells) -> object:
            position = index.get(column)
            return cells[position] if position is not None and position < len(cells) else None

        problems: list[str] = []
        company = " ".join(_cell_text(cell("company")).split())
        role = " ".join(_cell_text(cell("role")).split())
        if not company:
            problems.append("company is required")
        elif max(len(company), len(name_key(company))) > MAX_TEXT_LENGTH:
            # The key is checked too: lowercasing can make it longer than the name.
            problems.append(f"company is longer than {MAX_TEXT_LENGTH} characters")
        if not role:
            problems.append("role is required")
        elif max(len(role), len(text_key(role))) > MAX_TEXT_LENGTH:
            problems.append(f"role is longer than {MAX_TEXT_LENGTH} characters")

        values: dict[str, object] = {}
        for column, parser in (
            ("students", _parse_students),
            ("joining_date", _parse_date),
            ("domain", _parse_domain),
            ("careers_url", _parse_url),
            ("hr_email", _parse_hr_email),
        ):
            try:
                values[column] = parser(cell(column))
            except ValueError as exc:
                problems.append(str(exc))

        if not problems:
            key = (name_key(company), text_key(role), values["joining_date"])
            if key in seen:
                problems.append(f"duplicate of row {seen[key]}")
            else:
                seen[key] = number
        if problems:
            parsed.errors.append(RowError(row=number, message="; ".join(problems)))
            continue
        parsed.rows.append(
            OfferRow(
                row=number,
                company=company,
                role=role,
                students=values["students"],
                joining_date=values["joining_date"],
                domain=values["domain"],
                careers_url=values["careers_url"],
                hr_email=values["hr_email"],
            )
        )
    return parsed


# ---------- storing ----------


def import_rows(db: Session, college_id: str, parsed: ParsedSheet) -> ImportResult:
    """Upsert companies and offers for one college. Does not commit; the caller does."""
    result = ImportResult(rows_skipped=len(parsed.errors), errors=list(parsed.errors))

    companies = {
        company.name_key: company
        for company in db.scalars(select(Company).where(Company.college_id == college_id))
    }
    offers: dict[tuple[str, str, date, str], Offer] = {
        (offer.company_id, offer.role_key, offer.joining_date, offer.season): offer
        for offer in db.scalars(select(Offer).where(Offer.college_id == college_id))
    }

    for row in parsed.rows:
        key = name_key(row.company)
        company = companies.get(key)
        if company is None:
            company = Company(
                college_id=college_id,
                name=row.company,
                name_key=key,
                domain=row.domain,
                careers_url=row.careers_url,
                hr_email=row.hr_email,
            )
            db.add(company)
            db.flush()
            companies[key] = company
            result.companies_created += 1
        else:
            if row.domain and company.domain != row.domain:
                company.domain = row.domain
            if row.careers_url and company.careers_url != row.careers_url:
                company.careers_url = row.careers_url
            if row.hr_email and company.hr_email != row.hr_email:
                company.hr_email = row.hr_email

        season = season_for(row.joining_date)
        offer_key = (company.id, text_key(row.role), row.joining_date, season)
        offer = offers.get(offer_key)
        if offer is None:
            offer = Offer(
                college_id=college_id,
                company_id=company.id,
                role=row.role,
                role_key=text_key(row.role),
                student_count=row.students,
                joining_date=row.joining_date,
                season=season,
            )
            db.add(offer)
            offers[offer_key] = offer
            result.offers_created += 1
        elif offer.student_count != row.students:
            offer.student_count = row.students
            result.offers_updated += 1

    result.errors.sort(key=lambda error: error.row)
    return result
