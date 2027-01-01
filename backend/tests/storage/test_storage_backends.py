"""Local and S3 storage. S3 is moto's in-process fake; nothing leaves the machine."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import boto3
import pytest
from moto import mock_aws

from offerkavach.config import get_settings
from offerkavach.contracts.ports import ObjectStorage
from offerkavach.storage import local as local_module
from offerkavach.storage.factory import get_storage
from offerkavach.storage.local import LocalStorage
from offerkavach.storage.s3 import S3Storage

BUCKET = "offers-test-bucket"
REGION = "ap-south-1"


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    with mock_aws():
        boto3.client("s3", region_name=REGION).create_bucket(
            Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": REGION}
        )
        yield


@pytest.fixture(params=["local", "s3"])
def storage(request: pytest.FixtureRequest, tmp_path: Path) -> ObjectStorage:
    if request.param == "local":
        return LocalStorage(tmp_path / "store")
    request.getfixturevalue("aws")
    return S3Storage(BUCKET, region=REGION)


# ---------- behaviour both backends share ----------


def test_put_then_get_returns_the_same_bytes(storage: ObjectStorage):
    data = "साक्ष्य \x00 bytes".encode()
    storage.put("evidence/c1/snap.md", data, content_type="text/markdown")
    assert storage.get("evidence/c1/snap.md") == data


def test_put_replaces_an_existing_object(storage: ObjectStorage):
    storage.put("a/b.txt", b"one")
    storage.put("a/b.txt", b"two")
    assert storage.get("a/b.txt") == b"two"


def test_get_of_a_missing_key_raises_file_not_found(storage: ObjectStorage):
    with pytest.raises(FileNotFoundError):
        storage.get("missing/key.txt")


UNSAFE_KEYS = ["", "/etc/passwd", "../x.txt", "a/../../x.txt", "a//b", "a/./b", "dir/", "a\\b"]


@pytest.mark.parametrize("key", UNSAFE_KEYS)
def test_unsafe_keys_are_refused(storage: ObjectStorage, key: str):
    with pytest.raises(ValueError):
        storage.put(key, b"x")
    with pytest.raises(ValueError):
        storage.get(key)
    with pytest.raises(ValueError):
        storage.url_for(key)


# ---------- local ----------


def test_local_writes_under_its_root_and_leaves_no_temp_files(tmp_path: Path):
    root = tmp_path / "store"
    LocalStorage(root).put("sheets/2027/offers.csv", b"company,role\n")
    assert (root / "sheets/2027/offers.csv").read_bytes() == b"company,role\n"
    assert [p.name for p in (root / "sheets/2027").iterdir()] == ["offers.csv"]


def test_local_url_is_a_file_url_to_the_stored_file(tmp_path: Path):
    store = LocalStorage(tmp_path / "store")
    store.put("evidence/a b.md", b"x")
    url = store.url_for("evidence/a b.md")
    assert url.startswith("file://")
    assert Path(unquote(urlsplit(url).path)).read_bytes() == b"x"


def test_local_refuses_a_key_that_a_symlink_takes_outside_the_root(tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"private")
    root = tmp_path / "store"
    root.mkdir()
    (root / "dir").symlink_to(outside, target_is_directory=True)
    (root / "file.txt").symlink_to(outside / "secret.txt")
    store = LocalStorage(root)

    for key in ("dir/secret.txt", "file.txt"):
        with pytest.raises(ValueError):
            store.get(key)
        with pytest.raises(ValueError):
            store.put(key, b"overwritten")
        with pytest.raises(ValueError):
            store.url_for(key)
    with pytest.raises(ValueError):
        store.put("dir/new.txt", b"x")
    assert (outside / "secret.txt").read_bytes() == b"private"
    assert [p.name for p in outside.iterdir()] == ["secret.txt"]


def test_local_follows_no_symlink_even_one_that_stays_inside_the_root(tmp_path: Path):
    root = tmp_path / "store"
    store = LocalStorage(root)
    store.put("real/a.txt", b"x")
    (root / "alias").symlink_to(root / "real", target_is_directory=True)
    (root / "a-link.txt").symlink_to(root / "real" / "a.txt")

    for key in ("alias/a.txt", "a-link.txt"):
        with pytest.raises(ValueError):
            store.get(key)
        with pytest.raises(ValueError):
            store.put(key, b"changed")
        with pytest.raises(ValueError):
            store.url_for(key)
    assert store.get("real/a.txt") == b"x"


def test_local_put_does_not_follow_a_directory_swapped_for_a_symlink_mid_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The check/use race: a directory is replaced by a link after it was found to be fine."""
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "store"
    store = LocalStorage(root)
    real_mkdir = os.mkdir

    def mkdir_then_swap(path, *args, **kwargs):
        real_mkdir(path, *args, **kwargs)
        if path == "dir":  # another process steps in right after the directory is made
            (root / "dir").rmdir()
            (root / "dir").symlink_to(outside, target_is_directory=True)

    monkeypatch.setattr(os, "mkdir", mkdir_then_swap)
    with pytest.raises(ValueError):
        store.put("dir/new.txt", b"x")
    assert list(outside.iterdir()) == []


def test_local_get_does_not_follow_a_directory_swapped_for_a_symlink_mid_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    outside = tmp_path / "outside"
    (outside / "b").mkdir(parents=True)
    (outside / "b" / "c.txt").write_bytes(b"private")
    root = tmp_path / "store"
    store = LocalStorage(root)
    store.put("a/b/c.txt", b"x")
    real_open = os.open

    def open_then_swap(path, flags, *args, **kwargs):
        fd = real_open(path, flags, *args, **kwargs)
        if path == "a":  # "a" is open and was a real directory; now "a/b" turns into a link
            shutil.rmtree(root / "a" / "b")
            (root / "a" / "b").symlink_to(outside / "b", target_is_directory=True)
        return fd

    monkeypatch.setattr(os, "open", open_then_swap)
    with pytest.raises(ValueError):
        store.get("a/b/c.txt")


def test_local_get_of_a_key_under_a_file_or_a_missing_folder_is_not_found(tmp_path: Path):
    store = LocalStorage(tmp_path / "store")
    with pytest.raises(FileNotFoundError):
        store.get("a.txt")  # the root itself does not exist yet
    store.put("a.txt", b"x")
    for key in ("a.txt/b.txt", "none/b.txt"):
        with pytest.raises(FileNotFoundError):
            store.get(key)
    assert store.url_for("none/b.txt").endswith("/store/none/b.txt")


def test_local_without_directory_relative_calls_still_keeps_keys_inside_the_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(local_module, "_WALKS_BY_DIRECTORY", False)
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "store"
    store = LocalStorage(root)
    store.put("a/b.txt", b"x")
    assert store.get("a/b.txt") == b"x"
    assert store.url_for("a/b.txt").startswith("file://")
    with pytest.raises(FileNotFoundError):
        store.get("a/missing.txt")
    (root / "dir").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        store.put("dir/new.txt", b"x")
    assert list(outside.iterdir()) == []


def test_local_get_of_a_directory_is_not_found(tmp_path: Path):
    store = LocalStorage(tmp_path / "store")
    store.put("a/b.txt", b"x")
    with pytest.raises(FileNotFoundError):
        store.get("a")


# ---------- S3 ----------


def test_s3_stores_the_content_type(aws):
    S3Storage(BUCKET, region=REGION).put("a.md", b"# hi", content_type="text/markdown")
    head = boto3.client("s3", region_name=REGION).head_object(Bucket=BUCKET, Key="a.md")
    assert head["ContentType"] == "text/markdown"


def test_s3_url_is_presigned_for_that_key_and_expiry(aws):
    store = S3Storage(BUCKET, region=REGION)
    store.put("evidence/snap.md", b"x")
    url = urlsplit(store.url_for("evidence/snap.md", expires_seconds=900))
    query = parse_qs(url.query)
    assert BUCKET in url.netloc + url.path and url.path.endswith("/evidence/snap.md")
    assert query["X-Amz-Expires"] == ["900"]
    assert query["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert "X-Amz-Signature" in query


def test_s3_expiry_is_kept_within_what_s3_allows(aws):
    store = S3Storage(BUCKET, region=REGION)
    assert "X-Amz-Expires=604800" in store.url_for("k", expires_seconds=10**9)
    assert "X-Amz-Expires=1&" in store.url_for("k", expires_seconds=0) + "&"


def test_s3_other_errors_are_not_hidden(aws):
    with pytest.raises(Exception) as caught:
        S3Storage("no-such-bucket-here", region=REGION).get("k")
    assert not isinstance(caught.value, FileNotFoundError)


def test_s3_needs_a_bucket_name():
    with pytest.raises(ValueError, match="S3_BUCKET"):
        S3Storage("")


# ---------- factory ----------


@pytest.fixture
def clean_factory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    for name in ("STORAGE_BACKEND", "STORAGE_LOCAL_DIR", "S3_BUCKET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)  # keep a developer's .env out of the test
    get_settings.cache_clear()
    get_storage.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()
    get_storage.cache_clear()


def test_factory_defaults_to_local_storage_in_the_configured_directory(clean_factory, tmp_path):
    clean_factory.setenv("STORAGE_LOCAL_DIR", str(tmp_path / "data"))
    store = get_storage()
    assert isinstance(store, LocalStorage)
    store.put("k.txt", b"x")
    assert (tmp_path / "data" / "k.txt").exists()


def test_factory_builds_s3_storage(clean_factory, aws):
    clean_factory.setenv("STORAGE_BACKEND", "s3")
    clean_factory.setenv("S3_BUCKET", BUCKET)
    store = get_storage()
    assert isinstance(store, S3Storage)
    store.put("k.txt", b"x")
    assert store.get("k.txt") == b"x"


def test_factory_fails_clearly_without_a_bucket(clean_factory):
    clean_factory.setenv("STORAGE_BACKEND", "s3")
    with pytest.raises(ValueError, match="S3_BUCKET"):
        get_storage()
