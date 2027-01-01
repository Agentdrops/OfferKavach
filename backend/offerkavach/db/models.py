"""SQLAlchemy models. Portable types only, so tests can run on SQLite."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from offerkavach.contracts.domain import AlertState, Status


def _id() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(UTC)


def text_key(value: str) -> str:
    """Lowercased with runs of whitespace collapsed: the form used for de-duplication.

    The one definition of the key for names and other text: `name_key` and `role_key` columns and
    every lookup by them go through it. (`Evidence.url_key` is different: see `url_key`.)
    Lowercasing can lengthen a string ("İ" becomes two characters), so check the key's length,
    not the original's, before storing it in a sized column.
    """
    return " ".join(value.lower().split())


def url_key(url: str) -> str:
    """Fixed-length key for a URL, so uniqueness does not depend on index size limits."""
    return hashlib.sha256(url.strip().encode()).hexdigest()


def _key_of(column: str, make=text_key):
    """Column default that derives a key from another column of the row being inserted."""
    return lambda context: make(context.get_current_parameters()[column])


class Base(DeclarativeBase):
    pass


class College(Base):
    __tablename__ = "colleges"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String(255))
    # One college per name, whatever the capitalisation or spacing.
    name_key: Mapped[str] = mapped_column(String(255), unique=True, default=_key_of("name"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Officer(Base):
    __tablename__ = "officers"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    college_id: Mapped[str] = mapped_column(ForeignKey("colleges.id"), index=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str] = mapped_column(String(255))
    # Goes up by one on every password change. A token carries the value it was issued under
    # and is refused once the two differ, so changing the password signs out older sessions.
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    college: Mapped[College] = relationship()


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        UniqueConstraint("college_id", "name_key"),
        # Target of the tenant-aware foreign keys on offers and alerts.
        UniqueConstraint("id", "college_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    college_id: Mapped[str] = mapped_column(ForeignKey("colleges.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    name_key: Mapped[str] = mapped_column(String(255))  # lowercased, trimmed; for de-duplication
    domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    careers_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    hr_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default=Status.NOT_ENOUGH_INFO.value)
    status_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    offers: Mapped[list[Offer]] = relationship(back_populates="company")
    evidence: Mapped[list[Evidence]] = relationship(back_populates="company")
    alerts: Mapped[list[Alert]] = relationship(back_populates="company")


class Offer(Base):
    """One row of the uploaded sheet. Holds a head count, never student names."""

    __tablename__ = "offers"
    __table_args__ = (
        # The company must belong to the same college as the offer.
        ForeignKeyConstraint(
            ["company_id", "college_id"], ["companies.id", "companies.college_id"]
        ),
        UniqueConstraint("company_id", "role_key", "joining_date", "season"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    college_id: Mapped[str] = mapped_column(ForeignKey("colleges.id"), index=True)
    company_id: Mapped[str] = mapped_column(String(32), index=True)
    role: Mapped[str] = mapped_column(String(255))
    role_key: Mapped[str] = mapped_column(String(255), default=_key_of("role"))
    student_count: Mapped[int] = mapped_column(Integer)
    joining_date: Mapped[date] = mapped_column(Date)
    season: Mapped[str] = mapped_column(String(16))  # e.g. "2026-27"
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    outcome_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome_recorded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    company: Mapped[Company] = relationship(back_populates="offers")


class Monitor(Base):
    __tablename__ = "monitors"
    __table_args__ = (UniqueConstraint("provider", "external_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True)
    provider: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(16))
    target: Mapped[str] = mapped_column(Text)
    webhook_secret: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The callback address the provider was given, so a changed address can be detected.
    webhook_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ChangeEvent(Base):
    __tablename__ = "change_events"
    __table_args__ = (UniqueConstraint("provider", "external_event_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True)
    monitor_id: Mapped[str | None] = mapped_column(ForeignKey("monitors.id"), nullable=True)
    provider: Mapped[str] = mapped_column(String(32))
    external_event_id: Mapped[str] = mapped_column(String(255))
    summary: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        # The company must belong to the same college as the alert.
        ForeignKeyConstraint(
            ["company_id", "college_id"], ["companies.id", "companies.college_id"]
        ),
        # Target of the foreign key that keeps evidence with its own company's alerts.
        UniqueConstraint("id", "company_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    college_id: Mapped[str] = mapped_column(ForeignKey("colleges.id"), index=True)
    company_id: Mapped[str] = mapped_column(String(32), index=True)
    change_event_id: Mapped[str | None] = mapped_column(
        ForeignKey("change_events.id"), nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(255), unique=True)
    state: Mapped[str] = mapped_column(String(32), default=AlertState.INVESTIGATING.value)
    thread_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # When a worker last took this investigation; a fresh value means one is still running.
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    proposed_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    what_changed: Mapped[str | None] = mapped_column(Text, nullable=True)
    counter_arguments: Mapped[list] = mapped_column(JSON, default=list)
    students_affected: Mapped[int] = mapped_column(Integer, default=0)
    email_to: Mapped[str | None] = mapped_column(String(320), nullable=True)
    email_subject: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("officers.id"), nullable=True)
    # Which decision `decided_by` made ("approve", "edit" or "reject"), so a repeat of the same
    # decision can be told from a different one. Meaningful only while `decided_by` is set.
    decision: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # A new random value each time a decision is recorded. The job carries it, so the worker
    # can tell the decision it was sent for from a later one by the same officer.
    decision_token: Mapped[str | None] = mapped_column(String(32), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    company: Mapped[Company] = relationship(back_populates="alerts")
    evidence: Mapped[list[Evidence]] = relationship(
        back_populates="alert", overlaps="company,evidence"
    )
    backup_leads: Mapped[list[BackupLead]] = relationship(back_populates="alert")


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (
        UniqueConstraint("company_id", "url_key"),
        # An alert's evidence must be about that alert's company.
        ForeignKeyConstraint(["alert_id", "company_id"], ["alerts.id", "alerts.company_id"]),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True)
    alert_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    signal_type: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    url_key: Mapped[str] = mapped_column(String(64), default=_key_of("url", url_key))
    source_name: Mapped[str] = mapped_column(String(255))
    snippet: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    supports_risk: Mapped[bool] = mapped_column(Boolean, default=True)
    snapshot_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    company: Mapped[Company] = relationship(back_populates="evidence")
    alert: Mapped[Alert | None] = relationship(
        back_populates="evidence", overlaps="company,evidence"
    )


class BackupLead(Base):
    __tablename__ = "backup_leads"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    alert_id: Mapped[str] = mapped_column(ForeignKey("alerts.id"), index=True)
    company_name: Mapped[str] = mapped_column(String(255))
    role: Mapped[str | None] = mapped_column(String(255), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    alert: Mapped[Alert] = relationship(back_populates="backup_leads")
