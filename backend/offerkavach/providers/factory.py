"""WebIntelProvider factory. Add backends here; callers use `get_provider()` only."""

from __future__ import annotations

from functools import lru_cache

from offerkavach.config import get_settings
from offerkavach.contracts.ports import WebIntelProvider


@lru_cache
def get_provider() -> WebIntelProvider:
    settings = get_settings()
    backend = settings.web_provider
    if backend == "fake":
        from offerkavach.providers.fake import FakeProvider

        return FakeProvider()
    if backend == "contextdev":
        from offerkavach.providers.contextdev import ContextDevProvider

        return ContextDevProvider(
            api_key=settings.contextdev_api_key,
            base_url=settings.contextdev_base_url,
        )
    raise NotImplementedError(f"providers backend {backend!r} is not implemented yet")
