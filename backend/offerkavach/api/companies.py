"""Companies the college has offers from."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status

from offerkavach.api.schemas import CompanyDetail, CompanySummary, JobAccepted
from offerkavach.auth.deps import CurrentOfficer, DbSession, Queue, Storage
from offerkavach.contracts.domain import Job, JobType, Status
from offerkavach.db.models import Company
from offerkavach.services import views

router = APIRouter()


def _company_or_404(db: DbSession, college_id: str, company_id: str) -> Company:
    company = views.get_company(db, college_id, company_id)
    if company is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    return company


@router.get("")
def list_companies(
    officer: CurrentOfficer, db: DbSession, status: Status | None = None
) -> list[CompanySummary]:
    return views.list_companies(db, officer.college_id, status)


@router.get("/{company_id}")
def get_company(
    company_id: str, officer: CurrentOfficer, db: DbSession, storage: Storage
) -> CompanyDetail:
    company = _company_or_404(db, officer.college_id, company_id)
    return views.company_detail(company, storage)


@router.post("/{company_id}/investigate", status_code=status.HTTP_202_ACCEPTED)
def investigate(
    company_id: str, officer: CurrentOfficer, db: DbSession, queue: Queue
) -> JobAccepted:
    company = _company_or_404(db, officer.college_id, company_id)
    today = datetime.now(UTC).date().isoformat()
    job = Job(
        type=JobType.INVESTIGATE,
        idempotency_key=f"investigate:{company.id}:manual:{today}",
        payload={"company_id": company.id, "change_event_id": None, "reason": "manual"},
    )
    queue.enqueue(job)
    return JobAccepted(type=job.type.value, idempotency_key=job.idempotency_key)
