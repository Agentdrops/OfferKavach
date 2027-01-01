"""Login and the current officer."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select, update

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


def _signed_in(officer: Officer) -> LoginResponse:
    return LoginResponse(
        access_token=create_access_token(officer.id, version=officer.token_version),
        officer=officer_out(officer),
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
    return _signed_in(officer)


@router.get("/me")
def me(officer: CurrentOfficer) -> MeResponse:
    return MeResponse(officer=officer_out(officer))


@router.post("/password")
def change_password(
    body: ChangePasswordRequest, officer: CurrentOfficer, db: DbSession
) -> LoginResponse:
    """Change the password and sign out every other session.

    Answers like a login: the token that made this request stops working with the change, so
    the response carries its replacement.
    """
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
    # One UPDATE, conditional on the version this request was authenticated under: the new hash
    # and the version bump land together, and of two changes racing each other only one wins.
    changed = db.execute(
        update(Officer)
        .where(Officer.id == officer.id, Officer.token_version == officer.token_version)
        .values(
            password_hash=hash_password(body.new_password),
            token_version=Officer.token_version + 1,
        )
        .execution_options(synchronize_session=False)
    ).rowcount
    if changed != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your password was changed from another session just now. Sign in again.",
        )
    db.commit()
    db.refresh(officer)
    return _signed_in(officer)
