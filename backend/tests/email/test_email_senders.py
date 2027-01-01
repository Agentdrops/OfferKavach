import logging

import boto3
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from moto import mock_aws

from offerkavach.config import get_settings
from offerkavach.contracts.ports import OutgoingEmail
from offerkavach.email import factory
from offerkavach.email.console import ConsoleEmailSender
from offerkavach.email.errors import EmailOutcomeUnknownError, EmailSendError
from offerkavach.email.ses import SesEmailSender

REGION = "ap-south-1"
SENDER = "alerts@college.example"
EMAIL = OutgoingEmail(
    to="hr@acme.example",
    subject="Request to confirm joining dates",
    body="Dear HR, please confirm the joining dates.",
    reply_to="placement@college.example",
)


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    with mock_aws():
        yield


def test_console_sender_logs_and_returns_a_fresh_id(caplog):
    sender = ConsoleEmailSender(from_address=SENDER)
    with caplog.at_level(logging.INFO, logger="offerkavach.email.console"):
        first = sender.send(EMAIL)
        second = sender.send(EMAIL)
    assert first.startswith("console-") and second.startswith("console-")
    assert first != second
    assert "hr@acme.example" in caplog.text
    assert EMAIL.subject in caplog.text
    assert EMAIL.body in caplog.text


def test_ses_sender_sends_through_ses_v2(aws):
    boto3.client("sesv2", region_name=REGION).create_email_identity(EmailIdentity=SENDER)
    sender = SesEmailSender(from_address=SENDER, region=REGION)

    message_id = sender.send(EMAIL)
    assert message_id

    from moto.core import DEFAULT_ACCOUNT_ID
    from moto.sesv2 import sesv2_backends

    [sent] = sesv2_backends[DEFAULT_ACCOUNT_ID][REGION].core_backend.sent_messages
    assert sent.id == message_id
    assert sent.source == SENDER
    assert sent.destinations["ToAddresses"] == ["hr@acme.example"]
    assert sent.subject == EMAIL.subject
    assert EMAIL.body in str(sent.body)


def test_ses_request_shape():
    calls = []

    class Client:
        def send_email(self, **kwargs):
            calls.append(kwargs)
            return {"MessageId": "ses-123"}

    sender = SesEmailSender(from_address=SENDER, region=REGION, client=Client())
    assert sender.send(EMAIL) == "ses-123"
    [call] = calls
    assert call["FromEmailAddress"] == SENDER
    assert call["Destination"] == {"ToAddresses": ["hr@acme.example"]}
    assert call["ReplyToAddresses"] == ["placement@college.example"]
    assert call["Content"]["Simple"]["Subject"]["Data"] == EMAIL.subject
    assert call["Content"]["Simple"]["Body"]["Text"]["Data"] == EMAIL.body

    sender.send(OutgoingEmail(to="a@b.example", subject="s", body="b"))
    assert "ReplyToAddresses" not in calls[1]


def test_ses_rejection_is_reported_as_not_sent(aws):
    # The sender identity was never verified, so SES refuses the message.
    sender = SesEmailSender(from_address="unverified@college.example", region=REGION)
    with pytest.raises(EmailSendError) as info:
        sender.send(EMAIL)
    assert info.value.retryable is False


@pytest.mark.parametrize(
    ("exc", "retryable"),
    [
        (
            ClientError(
                {
                    "Error": {"Code": "TooManyRequestsException", "Message": "slow down"},
                    "ResponseMetadata": {"HTTPStatusCode": 429},
                },
                "SendEmail",
            ),
            True,
        ),
        (
            ClientError(
                {
                    "Error": {"Code": "RequestTimeoutException", "Message": "slow"},
                    "ResponseMetadata": {"HTTPStatusCode": 408},
                },
                "SendEmail",
            ),
            True,
        ),
        (
            ClientError(
                {
                    "Error": {"Code": "BadRequestException", "Message": "bad address"},
                    "ResponseMetadata": {"HTTPStatusCode": 400},
                },
                "SendEmail",
            ),
            False,
        ),
        (EndpointConnectionError(endpoint_url="https://email.example"), True),
    ],
)
def test_ses_errors_say_whether_to_retry(exc, retryable):
    class Client:
        def send_email(self, **kwargs):
            raise exc

    sender = SesEmailSender(from_address=SENDER, region=REGION, client=Client())
    with pytest.raises(EmailSendError) as info:
        sender.send(EMAIL)
    assert info.value.retryable is retryable


def test_ses_server_error_is_an_unknown_outcome_not_a_retry():
    # SES can accept a message and still answer 5xx; resending could email HR twice.
    class Client:
        def send_email(self, **kwargs):
            raise ClientError(
                {
                    "Error": {"Code": "InternalFailure", "Message": "oops"},
                    "ResponseMetadata": {"HTTPStatusCode": 500},
                },
                "SendEmail",
            )

    sender = SesEmailSender(from_address=SENDER, region=REGION, client=Client())
    with pytest.raises(EmailOutcomeUnknownError):
        sender.send(EMAIL)


@pytest.mark.parametrize("code", ["ThrottlingException", "RequestTimeoutException", "Boom"])
def test_ses_server_error_is_unknown_whatever_its_code(code):
    class Client:
        def send_email(self, **kwargs):
            raise ClientError(
                {"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": 503}},
                "SendEmail",
            )

    sender = SesEmailSender(from_address=SENDER, region=REGION, client=Client())
    with pytest.raises(EmailOutcomeUnknownError):
        sender.send(EMAIL)


def test_ses_client_does_not_retry_sends_by_itself(aws):
    sender = SesEmailSender(from_address=SENDER, region=REGION)
    assert sender._client.meta.config.retries["total_max_attempts"] == 1


def test_ses_unknown_failure_is_not_disguised_as_not_sent():
    class Client:
        def send_email(self, **kwargs):
            raise RuntimeError("socket closed mid-response")

    sender = SesEmailSender(from_address=SENDER, region=REGION, client=Client())
    with pytest.raises(RuntimeError):
        sender.send(EMAIL)


def test_factory_selects_backend(aws, monkeypatch):
    try:
        monkeypatch.setenv("EMAIL_BACKEND", "console")
        get_settings.cache_clear()
        factory.get_email_sender.cache_clear()
        assert isinstance(factory.get_email_sender(), ConsoleEmailSender)

        monkeypatch.setenv("EMAIL_BACKEND", "ses")
        monkeypatch.setenv("EMAIL_FROM", SENDER)
        monkeypatch.setenv("AWS_REGION", REGION)
        get_settings.cache_clear()
        factory.get_email_sender.cache_clear()
        sender = factory.get_email_sender()
        assert isinstance(sender, SesEmailSender)
        boto3.client("sesv2", region_name=REGION).create_email_identity(EmailIdentity=SENDER)
        assert sender.send(EMAIL)
    finally:
        get_settings.cache_clear()
        factory.get_email_sender.cache_clear()
