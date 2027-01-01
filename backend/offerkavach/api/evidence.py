"""Saved copies of evidence pages, served to the officer's own college only."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import select

from offerkavach.auth.deps import CurrentOfficer, DbSession, Storage
from offerkavach.db.models import Company, Evidence

router = APIRouter()


@router.get("/{evidence_id}/snapshot", response_class=PlainTextResponse)
def get_snapshot(
    evidence_id: str, officer: CurrentOfficer, db: DbSession, storage: Storage
) -> PlainTextResponse:
    row = db.scalar(
        select(Evidence)
        .join(Company, Company.id == Evidence.company_id)
        .where(Evidence.id == evidence_id, Company.college_id == officer.college_id)
    )
    if row is None or not row.snapshot_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No saved copy")
    try:
        data = storage.get(row.snapshot_key)
    except (FileNotFoundError, KeyError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No saved copy") from None
    # Plain text with nosniff: the copy is third-party page content and must never render as HTML.
    return PlainTextResponse(
        data.decode("utf-8", errors="replace"),
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )
