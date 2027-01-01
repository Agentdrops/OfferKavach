"""Queue factory. Add backends here; callers use `get_queue()` only."""

from __future__ import annotations

import threading

from offerkavach.config import get_settings
from offerkavach.contracts.ports import JobQueue
from offerkavach.queue.memory import MemoryQueue

_lock = threading.Lock()
_queue: JobQueue | None = None


def get_queue() -> JobQueue:
    """The process-wide queue. Locked so two first requests cannot build two queues."""
    global _queue
    if _queue is None:
        with _lock:
            if _queue is None:
                _queue = _build()
    return _queue


def _clear() -> None:
    global _queue
    with _lock:
        _queue = None


get_queue.cache_clear = _clear  # type: ignore[attr-defined]  # same reset hook lru_cache gave


def _build() -> JobQueue:
    settings = get_settings()
    backend = settings.queue_backend
    if backend == "memory":
        # In-process only: jobs enqueued by the API process are not seen by a separate
        # worker process. Use it for tests and single-process local runs.
        return MemoryQueue()
    if backend == "sqs":
        from offerkavach.queue.sqs import SqsQueue

        return SqsQueue(
            settings.sqs_queue_url,
            region=settings.aws_region,
            visibility_timeout=settings.sqs_visibility_timeout_seconds,
        )
    raise NotImplementedError(f"queue backend {backend!r} is not implemented yet")
