"""Amazon SQS job queue (standard queue).

What the infrastructure must match:

- Visibility timeout: `VISIBILITY_TIMEOUT_SECONDS` (900 s, 15 minutes). An investigation
  runs a deep agent for several minutes; the timeout must be longer than the longest run
  or SQS hands the same job to a second worker while the first is still working. The
  worker also passes this value on every receive, so the queue's own default only matters
  for other consumers. Set the queue default to 900 s as well.
- Dead-letter queue: attach a redrive policy with `maxReceiveCount = 5` to a DLQ with
  14-day retention, and alarm on `ApproximateNumberOfMessagesVisible > 0` on the DLQ. The
  worker itself gives up on a job after `offerkavach.worker.loop.MAX_ATTEMPTS` (4) deliveries and
  marks the alert failed, so the DLQ only receives jobs that crash the worker or cannot be
  parsed.
- Long polling: receives wait up to 20 s (the SQS maximum). Set
  `ReceiveMessageWaitTimeSeconds = 20` on the queue too.
- Delivery is at least once. Handlers are safe to run twice with the same idempotency key.
- IAM for the worker: `sqs:ReceiveMessage`, `sqs:DeleteMessage`,
  `sqs:ChangeMessageVisibility`; for the API: `sqs:SendMessage`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import boto3
from pydantic import ValidationError

from offerkavach.contracts.domain import Job
from offerkavach.contracts.ports import ReceivedJob

logger = logging.getLogger(__name__)

VISIBILITY_TIMEOUT_SECONDS = 900
NACK_DELAY_SECONDS = 30
MAX_LONG_POLL_SECONDS = 20
MAX_BATCH = 10


@dataclass(frozen=True)
class SqsReceivedJob(ReceivedJob):
    """A received job plus how many times SQS has delivered it (1 on first delivery).

    None when the server did not report a count; the worker then counts for itself.
    """

    receive_count: int | None = None


class SqsQueue:
    def __init__(
        self,
        queue_url: str,
        *,
        region: str | None = None,
        client: Any | None = None,
        visibility_timeout: int = VISIBILITY_TIMEOUT_SECONDS,
        nack_delay: int = NACK_DELAY_SECONDS,
    ) -> None:
        if not queue_url:
            raise ValueError("SQS_QUEUE_URL is required when QUEUE_BACKEND=sqs")
        self._url = queue_url
        self._client = client or boto3.client("sqs", region_name=region)
        self._visibility_timeout = visibility_timeout
        self._nack_delay = nack_delay

    def enqueue(self, job: Job) -> None:
        self._client.send_message(QueueUrl=self._url, MessageBody=job.model_dump_json())

    def receive(self, *, max_jobs: int = 1, wait_seconds: int = 10) -> list[ReceivedJob]:
        response = self._client.receive_message(
            QueueUrl=self._url,
            MaxNumberOfMessages=max(1, min(max_jobs, MAX_BATCH)),
            WaitTimeSeconds=max(0, min(wait_seconds, MAX_LONG_POLL_SECONDS)),
            VisibilityTimeout=self._visibility_timeout,
            # Both spellings: the first is current, the second is what older
            # SQS-compatible servers understand.
            MessageSystemAttributeNames=["ApproximateReceiveCount"],
            AttributeNames=["ApproximateReceiveCount"],
        )
        out: list[ReceivedJob] = []
        for message in response.get("Messages", []):
            try:
                job = Job.model_validate_json(message["Body"])
            except ValidationError as exc:
                # Not acknowledged: SQS redelivers it until the redrive policy moves it to
                # the dead-letter queue, where a person can look at it.
                logger.error(
                    "sqs message %s is not a valid job, leaving it for the dead-letter queue: %s",
                    message.get("MessageId"),
                    exc,
                )
                continue
            reported = message.get("Attributes", {}).get("ApproximateReceiveCount")
            count = int(reported) if reported else None
            out.append(
                SqsReceivedJob(job=job, receipt=message["ReceiptHandle"], receive_count=count)
            )
        return out

    def ack(self, receipt: str) -> None:
        self._client.delete_message(QueueUrl=self._url, ReceiptHandle=receipt)

    def nack(self, receipt: str) -> None:
        """Make the job visible again after a short delay, so a retry is not immediate."""
        self._client.change_message_visibility(
            QueueUrl=self._url, ReceiptHandle=receipt, VisibilityTimeout=self._nack_delay
        )
