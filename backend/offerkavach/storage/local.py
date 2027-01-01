"""Files on local disk, for local runs and tests.

`url_for` returns a `file://` URL. It opens on the machine running the API and nowhere else,
which is enough for local work; there is no expiry, so `expires_seconds` is ignored. Use S3 for
anything a browser on another machine must open.

Symbolic links are not followed at the storage root or anywhere below it: a key that passes
through one, or names one, is refused. `put` and `get` walk the key one directory at a time,
each opened relative to the one before and never through a link, so nothing that is swapped in
while they run can take them outside the root. Two limits remain. `url_for` checks the key and
then hands out a path, and whatever opens that path later follows it as it then is. And on a
system without directory-relative file calls (Windows) every part of the key is checked for a
link first and used afterwards, which leaves a gap between the two.

The root is the configured path with its links resolved once, when the storage is built, so a
root configured through a link (`/tmp/...` on macOS) works. If the resolved root is later
replaced by a link, every call fails with `OSError` (`ELOOP`). The directories above the root
are not guarded: whoever can change those owns the storage anyway.
"""

from __future__ import annotations

import errno
import os
import secrets
import stat
import tempfile
from pathlib import Path

_WALKS_BY_DIRECTORY = (
    hasattr(os, "O_NOFOLLOW")
    and {
        os.open,
        os.mkdir,
        os.stat,
        os.unlink,
        os.rename,
    }
    <= os.supports_dir_fd
)


def clean_key(key: str) -> str:
    """Reject keys that could escape the storage root or are not plain relative paths."""
    if not key or key.startswith("/") or "\\" in key or "\x00" in key:
        raise ValueError(f"invalid storage key: {key!r}")
    if any(part in ("", ".", "..") for part in key.split("/")):
        raise ValueError(f"invalid storage key: {key!r}")
    return key


def _is_link(name: str, directory: int) -> bool:
    try:
        return stat.S_ISLNK(os.stat(name, dir_fd=directory, follow_symlinks=False).st_mode)
    except OSError:
        return False


def _links_elsewhere(path: Path) -> bool:
    """A symbolic link or a Windows junction, looked at without following it."""
    return path.is_symlink() or path.is_junction()


class LocalStorage:
    def __init__(self, root: str | os.PathLike[str]) -> None:
        self._root = Path(root).resolve()

    def _open_parent(self, key: str, *, create: bool = False) -> tuple[int, str]:
        """(descriptor of the directory that holds `key`, the key's last part).

        Every directory on the way is opened relative to its parent with `O_NOFOLLOW`, so a
        link is refused at the moment it would be used, not in a check made beforehand. The
        caller closes the descriptor.
        """
        *folders, name = clean_key(key).split("/")
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
        if create:
            self._root.mkdir(parents=True, exist_ok=True)
        try:
            # The root was resolved when the storage was built, so its last part is a link only
            # if someone put one there since. O_NOFOLLOW refuses that here, at the time of use.
            directory = os.open(self._root, flags | os.O_NOFOLLOW)
        except OSError as exc:
            if self._root.is_symlink():  # Linux reports ENOTDIR here, macOS ELOOP
                raise self._root_is_a_link() from exc
            raise
        try:
            for folder in folders:
                if create:
                    try:
                        os.mkdir(folder, dir_fd=directory)
                    except FileExistsError:
                        pass
                try:
                    inner = os.open(folder, flags | os.O_NOFOLLOW, dir_fd=directory)
                except OSError as exc:
                    if _is_link(folder, directory):
                        raise ValueError(f"invalid storage key: {key!r}") from exc
                    raise
                os.close(directory)
                directory = inner
            return directory, name
        except BaseException:
            os.close(directory)
            raise

    def _root_is_a_link(self) -> OSError:
        # Not a ValueError: the key is fine, the storage directory is not. ELOOP is what the
        # system itself reports for a link met under O_NOFOLLOW, and it is neither "not found"
        # nor "not a directory", so `get` and `url_for` do not mistake it for a missing key.
        return OSError(errno.ELOOP, "the storage root is now a symbolic link", str(self._root))

    def _path(self, key: str) -> Path:
        """Check-then-use path, for systems that cannot walk by directory descriptor.

        Refuses what the descriptor walk refuses: a link at the root, at any folder of the key
        or at its last part, whether or not it points inside the root. The difference is only
        that the check comes before the use.
        """
        parts = clean_key(key).split("/")
        if _links_elsewhere(self._root):
            raise self._root_is_a_link()
        path = self._root
        for part in parts:
            path = path / part
            if _links_elsewhere(path):
                raise ValueError(f"invalid storage key: {key!r}")
        # Anything the link test cannot see (another kind of reparse point, say) must still not
        # lead out of the root.
        if self._root not in path.resolve().parents:
            raise ValueError(f"invalid storage key: {key!r}")
        return path

    def put(self, key: str, data: bytes, *, content_type: str = "text/plain") -> None:
        """Write atomically. `content_type` is not kept: a local file has nowhere to hold it."""
        if not _WALKS_BY_DIRECTORY:
            return self._put_by_path(key, data)
        directory, name = self._open_parent(key, create=True)
        try:
            if _is_link(name, directory):
                raise ValueError(f"invalid storage key: {key!r}")
            tmp_name = f".tmp-{secrets.token_hex(8)}"
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
            fd = os.open(tmp_name, flags, 0o600, dir_fd=directory)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                # A rename replaces whatever has the name, a link included, and never writes
                # through it.
                os.replace(tmp_name, name, src_dir_fd=directory, dst_dir_fd=directory)
            except BaseException:
                try:
                    os.unlink(tmp_name, dir_fd=directory)
                except FileNotFoundError:
                    pass
                raise
        finally:
            os.close(directory)

    def _put_by_path(self, key: str, data: bytes) -> None:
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
        if not _WALKS_BY_DIRECTORY:
            path = self._path(key)
            if not path.is_file():
                raise FileNotFoundError(key)
            return path.read_bytes()
        try:
            directory, name = self._open_parent(key)
        except (FileNotFoundError, NotADirectoryError):
            raise FileNotFoundError(key) from None
        try:
            # O_NONBLOCK: opening a pipe someone left under the name must not hang.
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
            try:
                fd = os.open(name, flags, dir_fd=directory)
            except FileNotFoundError:
                raise FileNotFoundError(key) from None
            except OSError as exc:
                if _is_link(name, directory):
                    raise ValueError(f"invalid storage key: {key!r}") from exc
                raise
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise FileNotFoundError(key)  # a directory, or something that is no file
                handle = os.fdopen(fd, "rb")
            except BaseException:
                os.close(fd)
                raise
            with handle:
                return handle.read()
        finally:
            os.close(directory)

    def url_for(self, key: str, *, expires_seconds: int = 3600) -> str:
        if not _WALKS_BY_DIRECTORY:
            return self._path(key).as_uri()
        try:
            directory, name = self._open_parent(key)
        except (FileNotFoundError, NotADirectoryError):
            pass  # nothing stored there yet; the address is still the right one
        else:
            try:
                if _is_link(name, directory):
                    raise ValueError(f"invalid storage key: {key!r}")
            finally:
                os.close(directory)
        return self._root.joinpath(*clean_key(key).split("/")).as_uri()
