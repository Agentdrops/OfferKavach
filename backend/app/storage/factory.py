"""ObjectStorage factory. Add backends here; callers use `get_storage()` only."""

from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.contracts.ports import ObjectStorage


@lru_cache
def get_storage() -> ObjectStorage:
    settings = get_settings()
    backend = settings.storage_backend
    if backend == "local":
        from app.storage.local import LocalStorage

        return LocalStorage(settings.storage_local_dir)
    if backend == "s3":
        from app.storage.s3 import S3Storage

        return S3Storage(settings.s3_bucket, region=settings.aws_region)
    raise NotImplementedError(f"storage backend {backend!r} is not implemented yet")
