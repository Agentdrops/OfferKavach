"""FastAPI dependencies shared by the routers: database session, current officer, queue, storage."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from offerkavach.auth.tokens import InvalidToken, decode_access_token
from offerkavach.contracts.ports import JobQueue, ObjectStorage
from offerkavach.db.models import Officer
from offerkavach.db.session import get_db
from offerkavach.queue.factory import get_queue
from offerkavach.storage.factory import get_storage

_bearer = HTTPBearer(auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_officer(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Officer:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()
    try:
        token = decode_access_token(credentials.credentials)
    except InvalidToken:
        raise _unauthorized() from None
    officer = db.get(Officer, token.officer_id)
    # A password change raises the officer's version, which ends every token issued before it.
    if officer is None or token.version != officer.token_version:
        raise _unauthorized()
    return officer


CurrentOfficer = Annotated[Officer, Depends(get_current_officer)]
Queue = Annotated[JobQueue, Depends(get_queue)]
Storage = Annotated[ObjectStorage, Depends(get_storage)]
