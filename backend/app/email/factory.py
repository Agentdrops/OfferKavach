"""EmailSender factory. Add backends here; callers use `get_email_sender()` only."""

from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.contracts.ports import EmailSender


@lru_cache
def get_email_sender() -> EmailSender:
    backend = get_settings().email_backend
    raise NotImplementedError(f"email backend {backend!r} is not implemented yet")
