"""Queue factory. Add backends here; callers use `get_queue()` only."""

from __future__ import annotations

from functools import lru_cache

from offerkavach.config import get_settings
from offerkavach.contracts.ports import JobQueue
from offerkavach.queue.memory import MemoryQueue


@lru_cache
def get_queue() -> JobQueue:
    settings = get_settings()
    backend = settings.queue_backend
    if backend == "memory":
        # In-process only: jobs enqueued by the API process are not seen by a separate
        # worker process. Use it for tests and single-process local runs.
        return MemoryQueue()
    if backend == "sqs":
        from offerkavach.queue.sqs import SqsQueue

        return SqsQueue(settings.sqs_queue_url, region=settings.aws_region)
    raise NotImplementedError(f"queue backend {backend!r} is not implemented yet")
