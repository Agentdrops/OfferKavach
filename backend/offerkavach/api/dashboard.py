"""Dashboard summary for the officer's college."""

from __future__ import annotations

from fastapi import APIRouter

from offerkavach.api.schemas import DashboardSummary
from offerkavach.auth.deps import CurrentOfficer, DbSession
from offerkavach.services.views import dashboard_summary

router = APIRouter()


@router.get("/summary")
def summary(officer: CurrentOfficer, db: DbSession) -> DashboardSummary:
    return dashboard_summary(db, officer.college_id)
