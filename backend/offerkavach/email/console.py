"""Email sender for local runs: logs the message instead of sending it."""

from __future__ import annotations

import logging
import uuid

from offerkavach.contracts.ports import OutgoingEmail

logger = logging.getLogger(__name__)


class ConsoleEmailSender:
    def __init__(self, *, from_address: str = "") -> None:
        self._from = from_address
        self.sent: list[tuple[str, OutgoingEmail]] = []

    def send(self, email: OutgoingEmail) -> str:
        message_id = f"console-{uuid.uuid4().hex}"
        self.sent.append((message_id, email))
        logger.info(
            "EMAIL (console, not sent) id=%s from=%s to=%s reply_to=%s subject=%s\n%s",
            message_id,
            self._from,
            email.to,
            email.reply_to,
            email.subject,
            email.body,
        )
        return message_id
