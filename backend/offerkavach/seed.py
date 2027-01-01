"""Create a college and its first officer.

    python -m offerkavach.seed --college "Example College" --email officer@example.edu \\
        --name "Asha Rao" --password "..."

Safe to run again: an officer whose email already exists is left unchanged.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from offerkavach.auth.passwords import hash_password
from offerkavach.db.models import College, Officer, text_key
from offerkavach.db.session import session_scope

MIN_PASSWORD_LENGTH = 10
# Column sizes in db.models; longer values would fail in the database instead of here.
MAX_NAME_LENGTH = 255
MAX_EMAIL_LENGTH = 320


def seed_officer(
    db: Session, *, college: str, email: str, name: str, password: str
) -> tuple[Officer, bool]:
    """Return the officer for `email` and whether it was created. Does not commit."""
    college = " ".join(college.split())
    email = email.strip().lower()
    name = " ".join(name.split())
    if not college or not name:
        raise ValueError("college and name must not be empty")
    if "@" not in email or any(ch.isspace() for ch in email):
        raise ValueError("email is not valid")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    existing = db.scalar(select(Officer).where(Officer.email == email))
    if existing is not None:
        return existing, False

    # Size checks apply only when something is about to be created: a rerun for an officer
    # who already exists changes nothing and must keep succeeding.
    key = text_key(college)
    # The key is checked as well as the name: lowercasing can make it longer than the name.
    if len(college) > MAX_NAME_LENGTH or len(key) > MAX_NAME_LENGTH:
        raise ValueError(f"college must be at most {MAX_NAME_LENGTH} characters")
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError(f"name must be at most {MAX_NAME_LENGTH} characters")
    if len(email) > MAX_EMAIL_LENGTH:
        raise ValueError(f"email must be at most {MAX_EMAIL_LENGTH} characters")

    row = db.scalar(select(College).where(College.name_key == key))
    if row is None:
        row = College(name=college, name_key=key)
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
        except IntegrityError:
            # Another seed run created it between our read and our write.
            row = db.scalar(select(College).where(College.name_key == key))
            if row is None:
                raise
    officer = Officer(
        college_id=row.id, email=email, name=name, password_hash=hash_password(password)
    )
    db.add(officer)
    db.flush()
    return officer, True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m offerkavach.seed", description=__doc__.split("\n")[0]
    )
    parser.add_argument("--college", required=True, help="college name")
    parser.add_argument("--email", required=True, help="officer login email")
    parser.add_argument("--name", required=True, help="officer name")
    parser.add_argument(
        "--password",
        default=os.environ.get("SEED_PASSWORD"),
        help="officer password; prefer the SEED_PASSWORD environment variable, which keeps it "
        "out of shell history and process listings",
    )
    args = parser.parse_args(argv)
    if not args.password:
        parser.error("give --password or set SEED_PASSWORD")

    try:
        with session_scope() as db:
            officer, created = seed_officer(
                db, college=args.college, email=args.email, name=args.name, password=args.password
            )
            college_name = officer.college.name
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if created:
        print(f"Created officer {officer.email} at {college_name}.")
    else:
        print(f"Officer {officer.email} already exists at {college_name}; nothing changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
