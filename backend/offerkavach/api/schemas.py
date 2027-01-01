"""Request and response models for the HTTP API. Shapes follow the v1 design spec."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from offerkavach.contracts.domain import AlertState, Decision, Outcome, SignalType, Status


def _as_utc(value: datetime) -> datetime:
    # SQLite hands back naive datetimes; everything stored is UTC.
    return value if value.tzinfo else value.replace(tzinfo=UTC)


UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]

_EMAIL_RE = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- auth ----------


class LoginRequest(BaseModel):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=10, max_length=1024)


class OfficerOut(BaseModel):
    id: str
    email: str
    name: str
    college_id: str
    college_name: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    officer: OfficerOut


class MeResponse(BaseModel):
    officer: OfficerOut


# ---------- offers ----------


class UploadError(BaseModel):
    row: int
    message: str


class UploadResponse(BaseModel):
    companies_created: int
    offers_created: int
    # Existing offers whose student count changed in this upload.
    offers_updated: int
    rows_skipped: int
    errors: list[UploadError]


class OfferOut(_Out):
    id: str
    company_id: str
    role: str
    student_count: int
    joining_date: date
    season: str
    outcome: Outcome | None
    outcome_note: str | None
    outcome_recorded_at: UtcDatetime | None


class OutcomeRequest(BaseModel):
    outcome: Outcome
    note: str | None = Field(default=None, max_length=5000)


# ---------- evidence, alerts ----------


class EvidenceOut(BaseModel):
    id: str
    signal_type: SignalType
    title: str
    url: str
    source_name: str
    snippet: str
    published_at: UtcDatetime | None
    captured_at: UtcDatetime
    supports_risk: bool
    snapshot_url: str | None


class BackupLeadOut(_Out):
    company_name: str
    role: str | None
    url: str | None
    note: str | None


class AlertSummary(BaseModel):
    id: str
    company_id: str
    company_name: str
    state: AlertState
    proposed_status: Status | None
    summary: str | None
    students_affected: int
    created_at: UtcDatetime
    updated_at: UtcDatetime


class AlertDetail(AlertSummary):
    what_changed: str | None
    counter_arguments: list[str]
    evidence: list[EvidenceOut]
    email_to: str | None
    email_subject: str | None
    email_body: str | None
    backup_leads: list[BackupLeadOut]
    # True from the officer's decision until the worker has acted on it.
    decision_pending: bool
    # Why the last check or send did not go through, in words an officer can act on.
    error: str | None


class DecisionRequest(BaseModel):
    decision: Decision
    email_to: str | None = Field(default=None, max_length=320)
    email_subject: str | None = Field(default=None, max_length=998)
    email_body: str | None = Field(default=None, max_length=50_000)

    @field_validator("email_to")
    @classmethod
    def _valid_address(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not _EMAIL_RE.fullmatch(value):
            raise ValueError("email_to must be a single email address")
        return value

    @field_validator("email_subject")
    @classmethod
    def _single_line(cls, value: str | None) -> str | None:
        if value is not None and ("\n" in value or "\r" in value):
            raise ValueError("email_subject must be a single line")
        return value


class DismissRequest(BaseModel):
    note: str | None = Field(default=None, max_length=5000)


# ---------- companies, dashboard ----------


class CompanySummary(BaseModel):
    id: str
    name: str
    domain: str | None
    status: Status
    status_reason: str | None
    status_updated_at: UtcDatetime | None
    students_total: int
    next_joining_date: date | None
    open_alerts: int


class CompanyDetail(CompanySummary):
    careers_url: str | None
    offers: list[OfferOut]
    evidence: list[EvidenceOut]
    alerts: list[AlertSummary]


class JobAccepted(BaseModel):
    job: str = "accepted"
    type: str
    idempotency_key: str


class DashboardSummary(BaseModel):
    counts: dict[Status, int]
    students_at_risk: int
    open_alerts: int
    next_joining_date: date | None
