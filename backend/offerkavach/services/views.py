"""Read models: build API response objects from rows, always scoped to one college."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from offerkavach.api.schemas import (
    AlertDetail,
    AlertSummary,
    BackupLeadOut,
    CompanyDetail,
    CompanySummary,
    DashboardSummary,
    EvidenceOut,
    OfferOut,
)
from offerkavach.contracts.domain import AlertState, SignalType, Status
from offerkavach.contracts.ports import ObjectStorage
from offerkavach.db.models import Alert, Company, Evidence, Offer

# An alert is open while it waits for the officer.
OPEN_ALERT_STATES = (AlertState.AWAITING_REVIEW.value,)
AT_RISK_STATUSES = (Status.ASK_HR.value, Status.PREPARE_BACKUP.value)


def today_utc() -> date:
    return datetime.now(UTC).date()


def _known(enum: type, value: str | None, fallback):
    try:
        return enum(value)
    except ValueError:
        return fallback


# ---------- lookups (404 material) ----------


def get_company(db: Session, college_id: str, company_id: str) -> Company | None:
    return db.scalar(
        select(Company).where(Company.id == company_id, Company.college_id == college_id)
    )


def get_alert(db: Session, college_id: str, alert_id: str) -> Alert | None:
    return db.scalar(
        select(Alert)
        .where(Alert.id == alert_id, Alert.college_id == college_id)
        .options(selectinload(Alert.company))
    )


# ---------- evidence, alerts ----------


def _snapshot_url(row: Evidence, storage: ObjectStorage) -> str | None:
    if not row.snapshot_key:
        return None
    url = storage.url_for(row.snapshot_key)
    if url.startswith(("https://", "http://")):
        return url
    # Local storage has no web address; the API serves the copy itself.
    return f"/api/v1/evidence/{row.id}/snapshot"


def evidence_out(row: Evidence, storage: ObjectStorage) -> EvidenceOut:
    return EvidenceOut(
        id=row.id,
        signal_type=_known(SignalType, row.signal_type, SignalType.OTHER),
        title=row.title,
        url=row.url,
        source_name=row.source_name,
        snippet=row.snippet,
        published_at=row.published_at,
        captured_at=row.captured_at,
        supports_risk=row.supports_risk,
        snapshot_url=_snapshot_url(row, storage),
    )


def _evidence_list(rows: Sequence[Evidence], storage: ObjectStorage) -> list[EvidenceOut]:
    ordered = sorted(rows, key=lambda row: (row.captured_at, row.id), reverse=True)
    return [evidence_out(row, storage) for row in ordered]


def _alert_fields(alert: Alert) -> dict:
    return {
        "id": alert.id,
        "company_id": alert.company_id,
        "company_name": alert.company.name,
        "state": alert.state,
        "proposed_status": alert.proposed_status,
        "summary": alert.summary,
        "students_affected": alert.students_affected,
        "created_at": alert.created_at,
        "updated_at": alert.updated_at,
    }


def alert_summary(alert: Alert) -> AlertSummary:
    return AlertSummary(**_alert_fields(alert))


def alert_detail(alert: Alert, storage: ObjectStorage) -> AlertDetail:
    return AlertDetail(
        **_alert_fields(alert),
        what_changed=alert.what_changed,
        counter_arguments=[str(item) for item in alert.counter_arguments or []],
        evidence=_evidence_list(alert.evidence, storage),
        email_to=alert.email_to,
        email_subject=alert.email_subject,
        email_body=alert.email_body,
        backup_leads=[BackupLeadOut.model_validate(lead) for lead in alert.backup_leads],
        decision_pending=(
            alert.state == AlertState.AWAITING_REVIEW.value and alert.decided_by is not None
        ),
        error=alert.error,
    )


def list_alerts(db: Session, college_id: str, state: AlertState | None) -> list[AlertSummary]:
    query = (
        select(Alert)
        .where(Alert.college_id == college_id)
        .options(selectinload(Alert.company))
        .order_by(Alert.created_at.desc(), Alert.id)
    )
    if state is not None:
        query = query.where(Alert.state == state.value)
    return [alert_summary(alert) for alert in db.scalars(query)]


# ---------- companies ----------


def _company_fields(
    company: Company, students: int, next_joining: date | None, open_alerts: int
) -> dict:
    return {
        "id": company.id,
        "name": company.name,
        "domain": company.domain,
        "status": company.status,
        "status_reason": company.status_reason,
        "status_updated_at": company.status_updated_at,
        "students_total": students,
        "next_joining_date": next_joining,
        "open_alerts": open_alerts,
    }


def _aggregates(
    db: Session, college_id: str, today: date
) -> tuple[dict[str, int], dict[str, date], dict[str, int]]:
    """Per-company student totals, next joining dates and open alert counts, in three queries."""
    students = dict(
        db.execute(
            select(Offer.company_id, func.sum(Offer.student_count))
            .where(Offer.college_id == college_id)
            .group_by(Offer.company_id)
        ).all()
    )
    next_joining = dict(
        db.execute(
            select(Offer.company_id, func.min(Offer.joining_date))
            .where(Offer.college_id == college_id, Offer.joining_date >= today)
            .group_by(Offer.company_id)
        ).all()
    )
    open_alerts = dict(
        db.execute(
            select(Alert.company_id, func.count())
            .where(Alert.college_id == college_id, Alert.state.in_(OPEN_ALERT_STATES))
            .group_by(Alert.company_id)
        ).all()
    )
    return students, next_joining, open_alerts


def list_companies(
    db: Session, college_id: str, status: Status | None, *, today: date | None = None
) -> list[CompanySummary]:
    students, next_joining, open_alerts = _aggregates(db, college_id, today or today_utc())
    query = select(Company).where(Company.college_id == college_id).order_by(Company.name_key)
    if status is not None:
        query = query.where(Company.status == status.value)
    return [
        CompanySummary(
            **_company_fields(
                company,
                int(students.get(company.id, 0)),
                next_joining.get(company.id),
                open_alerts.get(company.id, 0),
            )
        )
        for company in db.scalars(query)
    ]


def company_detail(
    company: Company, storage: ObjectStorage, *, today: date | None = None
) -> CompanyDetail:
    today = today or today_utc()
    offers = sorted(company.offers, key=lambda offer: (offer.joining_date, offer.role))
    alerts = sorted(company.alerts, key=lambda alert: alert.created_at, reverse=True)
    upcoming = [offer.joining_date for offer in offers if offer.joining_date >= today]
    return CompanyDetail(
        **_company_fields(
            company,
            sum(offer.student_count for offer in offers),
            min(upcoming, default=None),
            sum(1 for alert in alerts if alert.state in OPEN_ALERT_STATES),
        ),
        careers_url=company.careers_url,
        offers=[OfferOut.model_validate(offer) for offer in offers],
        evidence=_evidence_list(company.evidence, storage),
        alerts=[alert_summary(alert) for alert in alerts],
    )


# ---------- dashboard ----------


def dashboard_summary(
    db: Session, college_id: str, *, today: date | None = None
) -> DashboardSummary:
    today = today or today_utc()
    counts = {status: 0 for status in Status}
    for value, count in db.execute(
        select(Company.status, func.count())
        .where(Company.college_id == college_id)
        .group_by(Company.status)
    ):
        status = _known(Status, value, None)
        if status is not None:
            counts[status] += count

    students_at_risk = db.scalar(
        select(func.coalesce(func.sum(Offer.student_count), 0))
        .join(Company, Company.id == Offer.company_id)
        .where(Offer.college_id == college_id, Company.status.in_(AT_RISK_STATUSES))
    )
    open_alerts = db.scalar(
        select(func.count())
        .select_from(Alert)
        .where(Alert.college_id == college_id, Alert.state.in_(OPEN_ALERT_STATES))
    )
    next_joining = db.scalar(
        select(func.min(Offer.joining_date)).where(
            Offer.college_id == college_id, Offer.joining_date >= today
        )
    )
    return DashboardSummary(
        counts=counts,
        students_at_risk=int(students_at_risk or 0),
        open_alerts=int(open_alerts or 0),
        next_joining_date=next_joining,
    )
