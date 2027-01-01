"""Offer sheet upload and recorded outcomes."""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from offerkavach.api.schemas import OfferOut, OutcomeRequest, UploadError, UploadResponse
from offerkavach.auth.deps import CurrentOfficer, DbSession, Queue, Storage
from offerkavach.contracts.domain import Job, JobType
from offerkavach.db.models import Offer
from offerkavach.services.sheet_import import SheetError, import_rows, parse_sheet

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


@router.post("/upload")
def upload_offers(
    file: Annotated[UploadFile, File()],
    officer: CurrentOfficer,
    db: DbSession,
    queue: Queue,
    storage: Storage,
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

    now = datetime.now(UTC)
    if parsed.rows:
        # Keep the sheet as uploaded so an import can be traced back to its source. Only files
        # that passed the student-detail check get this far, and `parse_sheet` refuses a
        # workbook holding anything that check does not read (other sheets, far-away columns).
        suffix = ".xlsx" if (file.filename or "").lower().endswith(".xlsx") else ".csv"
        key = (
            f"uploads/{officer.college_id}/{now:%Y%m%dT%H%M%S}-"
            f"{hashlib.sha256(data).hexdigest()[:16]}{suffix}"
        )
        try:
            storage.put(key, data, content_type=file.content_type or "application/octet-stream")
        except Exception:
            logger.exception("could not store the uploaded sheet %s", key)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The file could not be saved just now. Nothing was imported; try again.",
            ) from None

    try:
        result = import_rows(db, officer.college_id, parsed)
        db.commit()
    except IntegrityError:
        # Another upload for this college wrote the same company or offer at the same moment.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Another upload was being saved at the same time. Upload the file again.",
        ) from None

    if parsed.rows:
        try:
            queue.enqueue(
                Job(
                    type=JobType.SYNC_MONITORS,
                    idempotency_key=f"sync_monitors:{officer.college_id}:{now.date().isoformat()}",
                    payload={"college_id": officer.college_id},
                )
            )
        except Exception:
            # The offers are saved. Uploading the same file again changes nothing in the
            # database and queues the monitoring job again.
            logger.exception("offers saved but the monitor sync job could not be queued")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Your offers were saved, but watching these companies could not be started. "
                    "Upload the same file again in a minute to start it."
                ),
            ) from None
    return UploadResponse(
        companies_created=result.companies_created,
        offers_created=result.offers_created,
        offers_updated=result.offers_updated,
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
