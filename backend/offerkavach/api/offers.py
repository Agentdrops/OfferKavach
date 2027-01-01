"""Offer sheet upload and recorded outcomes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from sqlalchemy import select

from offerkavach.api.schemas import OfferOut, OutcomeRequest, UploadError, UploadResponse
from offerkavach.auth.deps import CurrentOfficer, DbSession, Queue
from offerkavach.contracts.domain import Job, JobType
from offerkavach.db.models import Offer
from offerkavach.services.sheet_import import SheetError, import_rows, parse_sheet

router = APIRouter()

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


@router.post("/upload")
def upload_offers(
    file: Annotated[UploadFile, File()],
    officer: CurrentOfficer,
    db: DbSession,
    queue: Queue,
) -> UploadResponse:
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="The file is larger than 5 MB."
        )
    try:
        parsed = parse_sheet(file.filename or "", data)
    except SheetError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    result = import_rows(db, officer.college_id, parsed)
    db.commit()

    if parsed.rows:
        today = datetime.now(UTC).date().isoformat()
        queue.enqueue(
            Job(
                type=JobType.SYNC_MONITORS,
                idempotency_key=f"sync_monitors:{officer.college_id}:{today}",
                payload={"college_id": officer.college_id},
            )
        )
    return UploadResponse(
        companies_created=result.companies_created,
        offers_created=result.offers_created,
        rows_skipped=result.rows_skipped,
        errors=[UploadError(row=e.row, message=e.message) for e in result.errors],
    )


@router.post("/{offer_id}/outcome")
def record_outcome(
    offer_id: str, body: OutcomeRequest, officer: CurrentOfficer, db: DbSession
) -> OfferOut:
    offer = db.scalar(
        select(Offer).where(Offer.id == offer_id, Offer.college_id == officer.college_id)
    )
    if offer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Offer not found")
    offer.outcome = body.outcome.value
    offer.outcome_note = body.note
    offer.outcome_recorded_at = datetime.now(UTC)
    db.commit()
    return OfferOut.model_validate(offer)
