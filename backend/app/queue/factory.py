"""Queue factory. Add backends here; callers use `get_queue()` only."""

from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.contracts.ports import JobQueue
from app.queue.memory import MemoryQueue


@lru_cache
def get_queue() -> JobQueue:
    backend = get_settings().queue_backend
    if backend == "memory":
        return MemoryQueue()
    raise NotImplementedError(f"queue backend {backend!r} is not implemented yet")
