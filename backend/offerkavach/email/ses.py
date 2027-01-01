"""Amazon SES (API v2) email sender."""

from __future__ import annotations

from typing import Any

import boto3
from botocore.exceptions import ClientError, ConnectTimeoutError, EndpointConnectionError

from offerkavach.contracts.ports import OutgoingEmail
from offerkavach.email.errors import EmailSendError

_RETRYABLE_CODES = frozenset(
    {
        "TooManyRequestsException",
        "ThrottlingException",
        "Throttling",
        "LimitExceededException",
        "ServiceUnavailable",
        "InternalFailure",
        "InternalServiceErrorException",
        "RequestTimeout",
    }
)


class SesEmailSender:
    """Sends plain-text email with SES v2 `SendEmail`.

    The sender identity (`from_address` or its domain) must be verified in SES, and the
    account must be out of the SES sandbox to write to unverified recipients.
    """

    def __init__(self, *, from_address: str, region: str, client: Any | None = None) -> None:
        self._from = from_address
        self._client = client or boto3.client("sesv2", region_name=region)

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
            # SES answered with an error, so the message was not accepted.
            error = exc.response.get("Error", {})
            code = error.get("Code", "")
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            retryable = code in _RETRYABLE_CODES or status >= 500
            raise EmailSendError(
                f"SES rejected the email ({code}): {error.get('Message', exc)}",
                retryable=retryable,
            ) from exc
        except (EndpointConnectionError, ConnectTimeoutError) as exc:
            # No connection was made, so nothing was sent.
            raise EmailSendError(f"could not reach SES: {exc}", retryable=True) from exc
        return response["MessageId"]
