"""The case list: one row per past campus-offer season at one company."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from offerkavach.contracts.domain import Outcome

REQUIRED_COLUMNS = ("company", "outcome", "offer_date", "told_date", "hiring_close_date")
OPTIONAL_COLUMNS = ("aliases", "notes")


@dataclass(frozen=True)
class Case:
    row: int  # line number in the file, for messages
    company: str
    outcome: Outcome
    offer_date: date
    told_date: date | None
    hiring_close_date: date
    aliases: tuple[str, ...] = ()
    notes: str = ""

    @property
    def is_bad(self) -> bool:
        return self.outcome is not Outcome.HONOURED

    @property
    def names(self) -> tuple[str, ...]:
        return (self.company, *self.aliases)


@dataclass(frozen=True)
class CaseError:
    row: int  # 0 for a problem with the file as a whole
    message: str

    def __str__(self) -> str:
        return f"row {self.row}: {self.message}" if self.row else self.message


def parse_date(text: str) -> date:
    """ISO (2025-06-30) or DD/MM/YYYY, the two forms the offers sheet accepts."""
    text = text.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"{text!r} is not a date (use YYYY-MM-DD or DD/MM/YYYY)")


def load_cases(path: str | Path) -> tuple[list[Case], list[CaseError]]:
    """Read and validate the CSV. Lines starting with `#` and blank lines are skipped.

    Returns the valid cases and every problem found; a bad row never hides a later one.
    """
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return [], [CaseError(0, f"cannot read {path}: {exc.strerror or exc}")]

    numbered = [
        (n, line)
        for n, line in enumerate(text.splitlines(), start=1)
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not numbered:
        return [], [CaseError(0, "the file has no header row")]

    rows = list(csv.reader(line for _, line in numbered))
    header = [h.strip().lower() for h in rows[0]]
    errors: list[CaseError] = []
    missing = [c for c in REQUIRED_COLUMNS if c not in header]
    if missing:
        return [], [CaseError(0, f"missing column(s): {', '.join(missing)}")]
    duplicated = sorted({h for h in header if h and header.count(h) > 1})
    if duplicated:
        return [], [CaseError(0, f"column(s) appear twice: {', '.join(duplicated)}")]

    cases: list[Case] = []
    seen: dict[tuple[str, date], int] = {}
    for (line_no, _), values in zip(numbered[1:], rows[1:], strict=True):
        if len(values) > len(header):
            errors.append(
                CaseError(line_no, f"{len(values)} values but {len(header)} columns; quote commas")
            )
            continue
        record = dict(zip(header, (v.strip() for v in values), strict=False))
        case, problems = _parse_row(line_no, record)
        if case is not None:
            key = (case.company.lower(), case.offer_date)
            if key in seen:
                problems.append(f"same company and offer_date as row {seen[key]}")
                case = None
            else:
                seen[key] = line_no
        errors.extend(CaseError(line_no, p) for p in problems)
        if case is not None:
            cases.append(case)

    if not cases and not errors:
        errors.append(CaseError(0, "the file has a header but no cases"))
    return cases, errors


def _parse_row(line_no: int, record: dict[str, str]) -> tuple[Case | None, list[str]]:
    problems: list[str] = []

    company = record.get("company", "")
    if not company:
        problems.append("company is empty")

    outcome: Outcome | None = None
    raw_outcome = record.get("outcome", "").lower()
    try:
        outcome = Outcome(raw_outcome)
    except ValueError:
        allowed = ", ".join(o.value for o in Outcome)
        problems.append(f"outcome {raw_outcome!r} is not one of: {allowed}")

    dates: dict[str, date | None] = {}
    for column in ("offer_date", "told_date", "hiring_close_date"):
        raw = record.get(column, "")
        dates[column] = None
        if not raw:
            if column != "told_date":
                problems.append(f"{column} is empty")
            continue
        try:
            dates[column] = parse_date(raw)
        except ValueError as exc:
            problems.append(f"{column}: {exc}")

    offer, told, close = dates["offer_date"], dates["told_date"], dates["hiring_close_date"]
    told_raw = record.get("told_date", "")
    if outcome is Outcome.HONOURED and told_raw:
        problems.append("told_date must be empty when outcome is honoured")
    if outcome in (Outcome.DELAYED, Outcome.CANCELLED) and not told_raw:
        problems.append(f"told_date is required when outcome is {outcome.value}")
    if offer and told and told <= offer:
        problems.append("told_date must be after offer_date")
    if offer and close and close < offer:
        problems.append("hiring_close_date must not be before offer_date")

    if problems or outcome is None or offer is None or close is None:
        return None, problems

    aliases = tuple(
        dict.fromkeys(
            a.strip()
            for a in record.get("aliases", "").split(";")
            if a.strip() and a.strip().lower() != company.lower()
        )
    )
    return (
        Case(
            row=line_no,
            company=company,
            outcome=outcome,
            offer_date=offer,
            told_date=told if outcome is not Outcome.HONOURED else None,
            hiring_close_date=close,
            aliases=aliases,
            notes=record.get("notes", ""),
        ),
        [],
    )
