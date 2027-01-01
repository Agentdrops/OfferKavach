"""The job loop: receive, dispatch by type, then ack, nack or mark failed."""

from __future__ import annotations

import logging
import signal
import threading
from collections import Counter

from offerkavach.contracts.ports import JobQueue, ReceivedJob
from offerkavach.worker.deps import WorkerDeps
from offerkavach.worker.errors import is_retryable
from offerkavach.worker.handlers import HANDLERS, mark_alert_failed

logger = logging.getLogger(__name__)

# Deliveries of one job before the worker gives up and marks the alert failed. Keep it
# below the queue's redrive `maxReceiveCount` (5, see offerkavach/queue/sqs.py) so the worker
# records the failure before SQS moves the message to the dead-letter queue.
MAX_ATTEMPTS = 4
SQS_MAX_WAIT_SECONDS = 20


class Worker:
    def __init__(
        self,
        queue: JobQueue,
        deps: WorkerDeps | None = None,
        *,
        max_attempts: int = MAX_ATTEMPTS,
        wait_seconds: int = SQS_MAX_WAIT_SECONDS,
        idle_sleep: float = 1.0,
    ) -> None:
        self.queue = queue
        self.deps = deps or WorkerDeps()
        self.max_attempts = max_attempts
        self.wait_seconds = wait_seconds
        self.idle_sleep = idle_sleep
        self._stop = threading.Event()
        # Fallback count for queues that do not report how often a job was delivered.
        self._attempts: Counter[str] = Counter()

    def stop(self) -> None:
        """Ask the loop to exit after the job in hand, if any, is finished."""
        self._stop.set()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    def _attempt_number(self, received: ReceivedJob) -> int:
        reported = getattr(received, "receive_count", None)
        if isinstance(reported, int) and reported > 0:
            return reported
        key = f"{received.job.type.value}:{received.job.idempotency_key}"
        self._attempts[key] += 1
        return self._attempts[key]

    def _forget(self, received: ReceivedJob) -> None:
        self._attempts.pop(f"{received.job.type.value}:{received.job.idempotency_key}", None)

    def process(self, received: ReceivedJob) -> None:
        job = received.job
        attempt = self._attempt_number(received)
        handler = HANDLERS.get(job.type)
        try:
            if handler is None:
                raise ValueError(f"no handler for job type {job.type!r}")
            handler(job, self.deps)
        except Exception as exc:
            if is_retryable(exc) and attempt < self.max_attempts:
                logger.warning(
                    "job %s %s failed on attempt %d, will retry: %s",
                    job.type.value,
                    job.idempotency_key,
                    attempt,
                    exc,
                )
                self.queue.nack(received.receipt)
                return
            logger.exception(
                "job %s %s failed permanently on attempt %d",
                job.type.value,
                job.idempotency_key,
                attempt,
            )
            try:
                mark_alert_failed(job, f"{type(exc).__name__}: {exc}", self.deps)
            except Exception:
                # Could not record the failure. Do not ack: let the queue redeliver, and
                # after its receive limit move the job to the dead-letter queue.
                logger.exception("could not mark the alert failed; leaving the job unacked")
                self.queue.nack(received.receipt)
                return
            self._forget(received)
            self.queue.ack(received.receipt)
            return
        self._forget(received)
        self.queue.ack(received.receipt)
        logger.info("job %s %s done", job.type.value, job.idempotency_key)

    def run_once(self) -> int:
        """Receive and process one batch. Returns how many jobs were handled."""
        batch = self.queue.receive(max_jobs=1, wait_seconds=self.wait_seconds)
        for received in batch:
            self.process(received)
        return len(batch)

    def run_forever(self) -> None:
        logger.info("worker started")
        while not self.stopping:
            try:
                handled = self.run_once()
            except Exception:
                # A queue or bookkeeping error. Pause so a broken dependency is not hammered.
                logger.exception("worker loop error")
                handled = 0
            if handled == 0:
                # An empty long poll already waited; the in-memory queue returns at once.
                self._stop.wait(self.idle_sleep)
        logger.info("worker stopped")


def install_signal_handlers(worker: Worker) -> None:
    """SIGTERM and SIGINT finish the job in hand, then exit the loop.

    If the process is killed before the job finishes (give the container a stop timeout of
    two minutes or more), the job was never acknowledged, so the queue delivers it again
    after the visibility timeout. Handlers are safe to run twice.
    """

    def _handle(signum: int, _frame: object) -> None:
        logger.info("signal %s received: finishing the current job, then stopping", signum)
        worker.stop()

    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
