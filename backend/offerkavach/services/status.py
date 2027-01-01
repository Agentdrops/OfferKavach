"""Apply the status rules to a company's stored evidence."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from offerkavach.config import get_settings
from offerkavach.contracts.domain import SignalType, Status
from offerkavach.db.models import Company, Evidence
from offerkavach.services.rules import RuleEvidence, evaluate


def _signal(value: str) -> SignalType:
    try:
        return SignalType(value)
    except ValueError:
        return SignalType.OTHER


def recompute_company_status(
    db: Session, company_id: str, *, now: datetime | None = None
) -> Status:
    """Re-evaluate one company and write its status, reason and timestamp.

    Does not commit; the caller does. Raises LookupError if the company does not exist.
    """
    # Lock the row first (Postgres; a no-op on SQLite) so two investigations finishing together
    # cannot each read the evidence and have the older result written last.
    company = db.scalar(
        select(Company)
        .where(Company.id == company_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if company is None:
        raise LookupError(f"company {company_id!r} not found")
    now = now or datetime.now(UTC)
    settings = get_settings()

    rows = db.scalars(select(Evidence).where(Evidence.company_id == company_id)).all()
    outcome = evaluate(
        [
            RuleEvidence(
                id=row.id,
                signal_type=_signal(row.signal_type),
                url=row.url,
                supports_risk=row.supports_risk,
                captured_at=row.captured_at,
            )
            for row in rows
        ],
        now=now,
        window_days=settings.rules_window_days,
        min_coverage=settings.rules_min_coverage,
    )

    # Shown to the officer as written. The evidence itself is listed on the company page.
    reason = outcome.reason
    company.status = outcome.status.value
    company.status_reason = reason
    company.status_updated_at = now
    return outcome.status
