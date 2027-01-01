"""Files on local disk, for local runs and tests.

`url_for` returns a `file://` URL. It opens on the machine running the API and nowhere else,
which is enough for local work; there is no expiry, so `expires_seconds` is ignored. Use S3 for
anything a browser on another machine must open.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def clean_key(key: str) -> str:
    """Reject keys that could escape the storage root or are not plain relative paths."""
    if not key or key.startswith("/") or "\\" in key or "\x00" in key:
        raise ValueError(f"invalid storage key: {key!r}")
    if any(part in ("", ".", "..") for part in key.split("/")):
        raise ValueError(f"invalid storage key: {key!r}")
    return key


class LocalStorage:
    def __init__(self, root: str | os.PathLike[str]) -> None:
        self._root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        # Resolved before the check, so a symlink under the root cannot point a key outside it.
        path = self._root.joinpath(*clean_key(key).split("/")).resolve()
        if self._root not in path.parents:
            raise ValueError(f"invalid storage key: {key!r}")
        return path

    def put(self, key: str, data: bytes, *, content_type: str = "text/plain") -> None:
        """Write atomically. `content_type` is not kept: a local file has nowhere to hold it."""
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(tmp_name, path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    def get(self, key: str) -> bytes:
        """Raises `FileNotFoundError` when the key does not exist."""
        path = self._path(key)
        if not path.is_file():
            raise FileNotFoundError(key)
        return path.read_bytes()

    def url_for(self, key: str, *, expires_seconds: int = 3600) -> str:
        return self._path(key).as_uri()
