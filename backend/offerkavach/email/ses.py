"""Amazon SES (API v2) email sender."""

from __future__ import annotations

from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, ConnectTimeoutError, EndpointConnectionError

from offerkavach.contracts.ports import OutgoingEmail
from offerkavach.email.errors import EmailOutcomeUnknownError, EmailSendError

_RETRYABLE_CODES = frozenset(
    {
        "TooManyRequestsException",
        "ThrottlingException",
        "Throttling",
        "LimitExceededException",
        # The request did not arrive in full, so nothing was accepted.
        "RequestTimeout",
        "RequestTimeoutException",
    }
)
_RETRYABLE_STATUS = frozenset({408, 429})


class SesEmailSender:
    """Sends plain-text email with SES v2 `SendEmail`.

    The sender identity (`from_address` or its domain) must be verified in SES, and the
    account must be out of the SES sandbox to write to unverified recipients.
    """

    def __init__(self, *, from_address: str, region: str, client: Any | None = None) -> None:
        self._from = from_address
        # One attempt per call. The SDK's own retries would resend after a server error whose
        # first attempt may already have been accepted; retrying is the worker's decision.
        self._client = client or boto3.client(
            "sesv2",
            region_name=region,
            config=Config(retries={"total_max_attempts": 1, "mode": "standard"}),
        )

    def send(self, email: OutgoingEmail) -> str:
        request: dict[str, Any] = {
            "FromEmailAddress": self._from,
            "Destination": {"ToAddresses": [email.to]},
            "Content": {
                "Simple": {
                    "Subject": {"Data": email.subject, "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": email.body, "Charset": "UTF-8"}},
                }
            },
        }
        if email.reply_to:
            request["ReplyToAddresses"] = [email.reply_to]
        try:
            response = self._client.send_email(**request)
        except ClientError as exc:
            error = exc.response.get("Error", {})
            code = error.get("Code", "")
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            if status >= 500:
                # A server error can come back after SES accepted the message, whatever its
                # error code says (a timeout or throttling code included). Sending again
                # could put two emails in HR's inbox, so this is never treated as "not sent".
                raise EmailOutcomeUnknownError(
                    f"SES returned a server error ({code or status}); the email may or may not "
                    "have been sent"
                ) from exc
            # A 4xx answer: SES refused the request, so the message was not accepted.
            retryable = code in _RETRYABLE_CODES or status in _RETRYABLE_STATUS
            raise EmailSendError(
                f"SES rejected the email ({code}): {error.get('Message', exc)}",
                retryable=retryable,
            ) from exc
        except (EndpointConnectionError, ConnectTimeoutError) as exc:
            # No connection was made, so nothing was sent.
            raise EmailSendError(f"could not reach SES: {exc}", retryable=True) from exc
        return response["MessageId"]
