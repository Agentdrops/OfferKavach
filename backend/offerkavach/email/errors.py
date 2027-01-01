"""Errors raised by EmailSender adapters."""

from __future__ import annotations


class EmailSendError(Exception):
    """The provider did not accept the email, so it was not sent.

    Adapters raise this only when they know the message was not accepted. `retryable`
    tells the worker whether trying again later can help (throttling, provider outage) or
    not (bad address, unverified sender).
    """

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class EmailOutcomeUnknownError(Exception):
    """The provider may or may not have accepted the email.

    Sending is not idempotent, so the worker must not try again on its own: it keeps its send
    claim and hands the question to a person.
    """
