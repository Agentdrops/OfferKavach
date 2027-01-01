"""In-process queue for local runs and tests."""

from __future__ import annotations

import uuid
from collections import deque

from offerkavach.contracts.domain import Job
from offerkavach.contracts.ports import ReceivedJob


class MemoryQueue:
    def __init__(self) -> None:
        self._ready: deque[Job] = deque()
        self._in_flight: dict[str, Job] = {}

    def enqueue(self, job: Job) -> None:
        self._ready.append(job)

    def receive(self, *, max_jobs: int = 1, wait_seconds: int = 10) -> list[ReceivedJob]:
        out: list[ReceivedJob] = []
        while self._ready and len(out) < max_jobs:
            job = self._ready.popleft()
            receipt = uuid.uuid4().hex
            self._in_flight[receipt] = job
            out.append(ReceivedJob(job=job, receipt=receipt))
        return out

    def ack(self, receipt: str) -> None:
        self._in_flight.pop(receipt, None)

    def nack(self, receipt: str) -> None:
        job = self._in_flight.pop(receipt, None)
        if job is not None:
            self._ready.append(job)

    def __len__(self) -> int:
        return len(self._ready)
