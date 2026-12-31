"""ObjectStorage factory. Add backends here; callers use `get_storage()` only."""

from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.contracts.ports import ObjectStorage


@lru_cache
def get_storage() -> ObjectStorage:
    backend = get_settings().storage_backend
    raise NotImplementedError(f"storage backend {backend!r} is not implemented yet")
