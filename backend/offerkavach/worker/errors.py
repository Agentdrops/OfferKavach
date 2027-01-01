"""How the worker sorts failures into "try again" and "give up"."""

from __future__ import annotations

from offerkavach.contracts.ports import ProviderError
from offerkavach.email.errors import EmailSendError


class RetryableJobError(Exception):
    """The job may succeed if it is delivered again later."""


class PermanentJobError(Exception):
    """The job cannot succeed as it is. It is acknowledged and the alert is marked failed."""


class DecisionNotApplicableError(Exception):
    """An officer decision that cannot be carried out, found before anything was changed.

    The alert stays in review with the message in `alert.error`, so the officer can correct
    the decision (for example add a recipient) and decide again.
    """


_RETRYABLE_STATUS = frozenset({408, 409, 425, 429})
_RETRYABLE_NAMES = frozenset(
    {
        # model SDKs (anthropic, openai) and HTTP clients, matched by name to avoid imports
        "APIConnectionError",
        "APITimeoutError",
        "RateLimitError",
        "InternalServerError",
        "OverloadedError",
        "ServiceUnavailableError",
        # botocore
        "EndpointConnectionError",
        "ConnectTimeoutError",
        "ReadTimeoutError",
        "ConnectionClosedError",
        # database drivers and SQLAlchemy: lost or refused connections, lock timeouts
        "OperationalError",
        "InterfaceError",
    }
)
_RETRYABLE_AWS_CODES = frozenset(
    {
        "Throttling",
        "ThrottlingException",
        "TooManyRequestsException",
        "RequestLimitExceeded",
        "ServiceUnavailable",
        "InternalError",
        "InternalFailure",
        "RequestTimeout",
    }
)


def _one(exc: BaseException) -> bool | None:
    """True or False when this exception settles it, None when it says nothing."""
    if isinstance(exc, RetryableJobError):
        return True
    if isinstance(exc, PermanentJobError | DecisionNotApplicableError):
        return False
    if isinstance(exc, ProviderError | EmailSendError):
        return bool(exc.retryable)
    if isinstance(exc, ConnectionError | TimeoutError):
        return True
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and (status in _RETRYABLE_STATUS or status >= 500):
        return True
    response = getattr(exc, "response", None)
    if isinstance(response, dict):  # botocore ClientError
        code = response.get("Error", {}).get("Code", "")
        http = response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
        return code in _RETRYABLE_AWS_CODES or http >= 500
    if any(cls.__name__ in _RETRYABLE_NAMES for cls in type(exc).__mro__):
        return True
    return None


def is_retryable(exc: BaseException) -> bool:
    """Whether delivering the job again can help. Unknown failures are permanent.

    Looks through the chain of causes, because libraries wrap the original error.
    """
    seen = 0
    current: BaseException | None = exc
    while current is not None and seen < 6:
        verdict = _one(current)
        if verdict is not None:
            return verdict
        current = current.__cause__ or current.__context__
        seen += 1
    return False
