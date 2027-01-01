"""Login and the current officer."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.schemas import LoginRequest, LoginResponse, MeResponse, OfficerOut
from app.auth.deps import CurrentOfficer, DbSession
from app.auth.passwords import verify_password
from app.auth.tokens import create_access_token
from app.db.models import Officer

router = APIRouter()


def officer_out(officer: Officer) -> OfficerOut:
    return OfficerOut(
        id=officer.id,
        email=officer.email,
        name=officer.name,
        college_id=officer.college_id,
        college_name=officer.college.name,
    )


@router.post("/login")
def login(body: LoginRequest, db: DbSession) -> LoginResponse:
    email = body.email.strip().lower()
    officer = db.scalar(select(Officer).where(Officer.email == email))
    # One argon2 verification on both paths, so timing does not reveal which emails exist.
    valid = verify_password(body.password, officer.password_hash if officer else None)
    if officer is None or not valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password"
        )
    return LoginResponse(access_token=create_access_token(officer.id), officer=officer_out(officer))


@router.get("/me")
def me(officer: CurrentOfficer) -> MeResponse:
    return MeResponse(officer=officer_out(officer))
