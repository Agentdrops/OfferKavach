"""WebIntelProvider factory. Add backends here; callers use `get_provider()` only."""

from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.contracts.ports import WebIntelProvider


@lru_cache
def get_provider() -> WebIntelProvider:
    backend = get_settings().web_provider
    raise NotImplementedError(f"providers backend {backend!r} is not implemented yet")
