"""Shared domain types. Frozen contract: see docs/superpowers/specs."""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator


class Status(StrEnum):
    NO_WARNING_SIGNS = "no_warning_signs"
    ASK_HR = "ask_hr"
    PREPARE_BACKUP = "prepare_backup"
    NOT_ENOUGH_INFO = "not_enough_info"


class Outcome(StrEnum):
    HONOURED = "honoured"
    DELAYED = "delayed"
    CANCELLED = "cancelled"


class AlertState(StrEnum):
    INVESTIGATING = "investigating"
    AWAITING_REVIEW = "awaiting_review"
    EMAIL_SENT = "email_sent"
    REJECTED = "rejected"
    DISMISSED = "dismissed"
    FAILED = "failed"


class SignalType(StrEnum):
    LAYOFFS = "layoffs"
    OFFER_REVOKED = "offer_revoked"
    ONBOARDING_DELAY = "onboarding_delay"
    HIRING_FREEZE = "hiring_freeze"
    SHUTDOWN = "shutdown"
    CAREERS_PAGE_CHANGE = "careers_page_change"
    FUNDING_TROUBLE = "funding_trouble"
    COMPANY_STATEMENT = "company_statement"
    HIRING_ACTIVE = "hiring_active"
    OTHER = "other"


STRONG_SIGNALS: frozenset[SignalType] = frozenset(
    {
        SignalType.LAYOFFS,
        SignalType.OFFER_REVOKED,
        SignalType.ONBOARDING_DELAY,
        SignalType.HIRING_FREEZE,
        SignalType.SHUTDOWN,
    }
)


class JobType(StrEnum):
    INVESTIGATE = "investigate"
    RESUME = "resume"
    SYNC_MONITORS = "sync_monitors"


class Decision(StrEnum):
    APPROVE = "approve"
    EDIT = "edit"
    REJECT = "reject"


# One email address and nothing else. The only definition: uploads, dashboard edits and model
# drafts all match against this, with `fullmatch`.
EMAIL_ADDRESS = re.compile(r"[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+")


class EvidenceItem(BaseModel):
    """One sourced fact. `supports_risk` is False for evidence against the warning."""

    signal_type: SignalType
    title: str
    url: str
    source_name: str = Field(description="Publisher or site name, e.g. 'Moneycontrol'")
    snippet: str = Field(description="Short quote or summary taken from the page")
    published_at: datetime | None = None
    supports_risk: bool = True


class EmailDraft(BaseModel):
    to: str | None = Field(default=None, description="HR address if known, else null")

    @field_validator("to", mode="before")
    @classmethod
    def _one_plausible_address(cls, value: object) -> str | None:
        """Anything that is not a single address of storable length becomes "not known",
        so a malformed value from the model can never reach the email provider."""
        if not isinstance(value, str):
            return None
        value = value.strip()
        return value if len(value) <= 320 and EMAIL_ADDRESS.fullmatch(value) else None

    subject: str
    body: str


class BackupLeadItem(BaseModel):
    company_name: str
    role: str | None = None
    url: str | None = None
    note: str | None = None


class InvestigationResult(BaseModel):
    """What the agent returns. It carries no status: rules code decides that."""

    what_changed: str
    summary: str
    evidence: list[EvidenceItem] = Field(default_factory=list)
    counter_arguments: list[str] = Field(default_factory=list)
    email_draft: EmailDraft | None = None
    backup_leads: list[BackupLeadItem] = Field(default_factory=list)


class Job(BaseModel):
    type: JobType
    idempotency_key: str
    payload: dict = Field(default_factory=dict)
