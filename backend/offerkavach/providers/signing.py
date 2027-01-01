"""Timestamped HMAC webhook signatures: `t=<unix seconds>,v1=<hex>`.

`v1` is HMAC-SHA256 of `<t>.<raw body>` keyed with the monitor's secret. Adapters choose the
header name; the maths is shared so every adapter gets the same constant-time, replay-bounded check.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from collections.abc import Mapping

DEFAULT_TOLERANCE_SECONDS = 300
# Unix seconds need ten digits until the year 2286. A longer run of digits is not a timestamp, and
# a long enough one cannot be turned into a number at all.
_MAX_TIMESTAMP_DIGITS = 12


def get_header(headers: Mapping[str, str], name: str) -> str | None:
    """Case-insensitive lookup that works for plain dicts and framework header objects."""
    value = headers.get(name)
    if value is not None:
        return value
    wanted = name.lower()
    for key, val in headers.items():
        if key.lower() == wanted:
            return val
    return None


def _digest(secret: str, timestamp: str, body: bytes) -> str:
    message = timestamp.encode("ascii") + b"." + body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def sign(secret: str, body: bytes, *, timestamp: int | None = None) -> str:
    """Build a signature header value for `body`."""
    ts = str(int(time.time()) if timestamp is None else int(timestamp))
    return f"t={ts},v1={_digest(secret, ts, body)}"


def verify(
    header_value: str | None,
    body: bytes,
    secret: str,
    *,
    now: float | None = None,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
) -> bool:
    """True only for a well-formed, fresh signature made with `secret`. Never raises."""
    if not header_value or not secret:
        return False
    timestamp: str | None = None
    candidates: list[str] = []
    for part in header_value.split(","):
        key, sep, value = part.strip().partition("=")
        if not sep:
            return False
        if key == "t":
            timestamp = value
        elif key == "v1":
            candidates.append(value)
    if timestamp is None or not candidates:
        return False
    if not timestamp.isascii() or not timestamp.isdigit():
        return False
    if len(timestamp) > _MAX_TIMESTAMP_DIGITS:
        return False
    current = time.time() if now is None else now
    if abs(current - int(timestamp)) > tolerance_seconds:
        return False
    expected = _digest(secret, timestamp, body).encode("ascii")
    ok = False
    for candidate in candidates:
        # compare every candidate so timing does not depend on which one matched
        ok |= hmac.compare_digest(expected, candidate.encode("utf-8", "replace"))
    return ok
