"""EmailSender factory. Add backends here; callers use `get_email_sender()` only."""

from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.contracts.ports import EmailSender


@lru_cache
def get_email_sender() -> EmailSender:
    settings = get_settings()
    backend = settings.email_backend
    if backend == "console":
        from app.email.console import ConsoleEmailSender

        return ConsoleEmailSender(from_address=settings.email_from)
    if backend == "ses":
        from app.email.ses import SesEmailSender

        return SesEmailSender(from_address=settings.email_from, region=settings.aws_region)
    raise NotImplementedError(f"email backend {backend!r} is not implemented yet")
