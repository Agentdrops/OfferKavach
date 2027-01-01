"""JWT access tokens (HS256)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from offerkavach.config import get_settings

ALGORITHM = "HS256"


class InvalidToken(Exception):
    """The token is missing, malformed, expired or signed with another key."""


@dataclass(frozen=True)
class AccessToken:
    officer_id: str
    # The officer's `token_version` when the token was issued.
    version: int


def create_access_token(officer_id: str, *, version: int = 0, now: datetime | None = None) -> str:
    """Sign a token for the officer. `version` is the officer's current `token_version`; it is
    a counter, not a time, so a token issued in the same second as a password change is still
    told apart from one issued before it."""
    settings = get_settings()
    issued = now or datetime.now(UTC)
    claims = {
        "sub": officer_id,
        "ver": version,
        "iat": issued,
        "exp": issued + timedelta(minutes=settings.jwt_ttl_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)


def decode_access_token(token: str) -> AccessToken:
    """Return the officer id and token version carried by a valid token."""
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidToken(str(exc)) from exc
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise InvalidToken("token has no subject")
    # Tokens issued before versions existed carry none; they belong to version 0.
    version = claims.get("ver", 0)
    if isinstance(version, bool) or not isinstance(version, int):
        raise InvalidToken("token version is not a number")
    return AccessToken(officer_id=subject, version=version)
