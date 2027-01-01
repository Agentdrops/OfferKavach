"""Row builders for API tests."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy.orm import Session

from offerkavach.db.models import Alert, BackupLead, Company, Evidence, Offer
from tests.conftest import Tenant

FUTURE = date.today() + timedelta(days=120)


def add_company(db: Session, tenant: Tenant, name: str = "Acme Corp", **fields) -> Company:
    company = Company(college_id=tenant.college.id, name=name, name_key=name.lower(), **fields)
    db.add(company)
    db.commit()
    return company


def add_offer(
    db: Session, company: Company, students: int = 10, joining: date = FUTURE, role: str = "SDE"
) -> Offer:
    offer = Offer(
        college_id=company.college_id,
        company_id=company.id,
        role=role,
        student_count=students,
        joining_date=joining,
        season="2026-27",
    )
    db.add(offer)
    db.commit()
    return offer


def add_evidence(
    db: Session,
    company: Company,
    url: str = "https://news.example.com/acme-layoffs",
    *,
    signal_type: str = "layoffs",
    supports_risk: bool = True,
    alert: Alert | None = None,
    snapshot_key: str | None = None,
    captured_at: datetime | None = None,
) -> Evidence:
    evidence = Evidence(
        company_id=company.id,
        alert_id=alert.id if alert else None,
        signal_type=signal_type,
        title="Acme cuts staff",
        url=url,
        source_name="Example News",
        snippet="Acme said it would cut 10% of staff.",
        published_at=datetime(2026, 12, 20, tzinfo=UTC),
        supports_risk=supports_risk,
        snapshot_key=snapshot_key,
        captured_at=captured_at or datetime.now(UTC),
    )
    db.add(evidence)
    db.commit()
    return evidence


def add_alert(db: Session, company: Company, state: str = "awaiting_review", **fields) -> Alert:
    defaults = {
        "idempotency_key": f"investigate:{company.id}:{state}:{len(company.alerts)}",
        "thread_id": "thread-1",
        "proposed_status": "prepare_backup",
        "summary": "Acme announced layoffs.",
        "what_changed": "Careers page removed graduate roles.",
        "counter_arguments": ["The layoffs are in another business unit."],
        "students_affected": 10,
        "email_to": "hr@acme.test",
        "email_subject": "Confirming joining dates",
        "email_body": "Could you confirm the joining date for our students?",
    }
    alert = Alert(
        college_id=company.college_id, company_id=company.id, state=state, **(defaults | fields)
    )
    db.add(alert)
    db.commit()
    db.refresh(company)
    return alert


def add_backup_lead(db: Session, alert: Alert) -> BackupLead:
    lead = BackupLead(
        alert_id=alert.id,
        company_name="Globex",
        role="Graduate Engineer",
        url="https://globex.test/careers",
        note="Hiring for the same role.",
    )
    db.add(lead)
    db.commit()
    return lead
