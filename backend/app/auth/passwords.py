"""Password hashing with argon2id."""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()

# Verified against when the email is unknown, so both login paths cost one argon2 run.
_DUMMY_HASH = _hasher.hash("offer-dummy-password-never-matches")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Check a password. Pass None for an unknown account: it takes as long and returns False."""
    known = password_hash is not None
    try:
        _hasher.verify(password_hash if known else _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return known
