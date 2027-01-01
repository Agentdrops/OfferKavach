"""S3 storage. `url_for` returns a presigned GET URL that stops working after `expires_seconds`."""

from __future__ import annotations

from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from offerkavach.storage.local import clean_key

_MAX_PRESIGN_SECONDS = 7 * 24 * 3600  # the longest SigV4 allows


class S3Storage:
    def __init__(self, bucket: str, *, region: str | None = None, client: Any = None) -> None:
        if not bucket:
            raise ValueError("S3_BUCKET is not set")
        self._bucket = bucket
        self._client = client or boto3.client(
            "s3",
            region_name=region,
            config=Config(
                signature_version="s3v4", retries={"max_attempts": 3, "mode": "standard"}
            ),
        )

    def put(self, key: str, data: bytes, *, content_type: str = "text/plain") -> None:
        self._client.put_object(
            Bucket=self._bucket, Key=clean_key(key), Body=data, ContentType=content_type
        )

    def get(self, key: str) -> bytes:
        """Raises `FileNotFoundError` when the key does not exist, like `LocalStorage`."""
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=clean_key(key))
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                raise FileNotFoundError(key) from exc
            raise
        return response["Body"].read()

    def url_for(self, key: str, *, expires_seconds: int = 3600) -> str:
        return self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self._bucket, "Key": clean_key(key)},
            ExpiresIn=max(1, min(expires_seconds, _MAX_PRESIGN_SECONDS)),
        )
