"""Rows the monitoring tests need."""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy.orm import Session

from offerkavach.db.models import College, Company, Offer

NOW = datetime(2027, 1, 1, 6, 0, tzinfo=UTC)


def add_college(db: Session, name: str = "Test College") -> College:
    college = College(name=name)
    db.add(college)
    db.flush()
    return college


def add_company(
    db: Session,
    college: College,
    name: str,
    *,
    careers_url: str | None = None,
    offers: int = 1,
) -> Company:
    company = Company(
        college_id=college.id, name=name, name_key=name.lower(), careers_url=careers_url
    )
    db.add(company)
    db.flush()
    for _ in range(offers):
        db.add(
            Offer(
                college_id=college.id,
                company_id=company.id,
                role="Engineer",
                student_count=10,
                joining_date=date(2027, 7, 1),
                season="2026-27",
            )
        )
    db.flush()
    return company
