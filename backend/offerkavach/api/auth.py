"""Login and the current officer."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select

from offerkavach.api.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    MeResponse,
    OfficerOut,
)
from offerkavach.auth.deps import CurrentOfficer, DbSession
from offerkavach.auth.passwords import hash_password, verify_password
from offerkavach.auth.tokens import create_access_token
from offerkavach.db.models import Officer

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


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: ChangePasswordRequest, officer: CurrentOfficer, db: DbSession
) -> Response:
    if not verify_password(body.current_password, officer.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="The current password is not correct"
        )
    if body.new_password == body.current_password:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[
                {
                    "type": "value_error",
                    "loc": ["body", "new_password"],
                    "msg": "Choose a password different from the current one",
                }
            ],
        )
    officer.password_hash = hash_password(body.new_password)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
