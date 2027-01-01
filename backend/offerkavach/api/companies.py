"""Companies the college has offers from."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from offerkavach.api.schemas import CompanyDetail, CompanySummary, JobAccepted
from offerkavach.auth.deps import CurrentOfficer, DbSession, Queue, Storage
from offerkavach.contracts.domain import AlertState, Job, JobType, Status
from offerkavach.db.models import Alert, Company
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
    # The worker creates one alert per key. If today's check already exists, a second click,
    # tab or officer gets the same answer without queueing another run.
    #
    # A check that failed is the exception: "Check now" is how the officer retries it. The job
    # then carries `retry_failed`, which is what lets the worker run a failed alert again. The
    # worker will not restart an alert that got as far as a decision or a send attempt (that
    # needs a person, not a new run), so nothing is queued for those either.
    #
    # Reading and then queueing is not atomic, and does not need to be: two requests that both
    # queue the job are settled by the worker, which claims each alert's investigation with one
    # conditional UPDATE, so the second delivery runs nothing.
    existing = db.execute(
        select(Alert.state, Alert.decided_by, Alert.email_message_id, Alert.thread_id).where(
            Alert.idempotency_key == job.idempotency_key
        )
    ).one_or_none()
    if existing is None:
        queue.enqueue(job)
    elif (
        existing.state == AlertState.FAILED.value
        and existing.decided_by is None
        and existing.email_message_id is None
    ):
        job.payload["retry_failed"] = True
        # Names the failed attempt. Each attempt has its own thread, so of several retries
        # queued for the same failure only the first can start; the rest match nothing.
        job.payload["retry_thread"] = existing.thread_id
        queue.enqueue(job)
    return JobAccepted(type=job.type.value, idempotency_key=job.idempotency_key)
