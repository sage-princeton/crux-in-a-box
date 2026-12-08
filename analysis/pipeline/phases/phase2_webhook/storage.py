"""Durably spool verified webhook bodies under immutable private event keys."""

import base64
import hashlib
import os
import re
import stat
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from botocore.exceptions import ClientError

from . import MAX_BODY_BYTES, EventCollision, EventSpool, valid_event_id

_PREFIX = re.compile(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*")


def _event_key(event_id: str) -> str:
    """Build the canonical relative event key from a path-safe identifier."""
    if not valid_event_id(event_id):
        raise ValueError("Invalid event identifier")
    return f"events/{event_id}.json"


def _sync_directory(path: Path) -> None:
    """Sync directory entries after a durable local spool mutation."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class LocalSpool:
    """Write once using a mode-0600 staged inode and an atomic hard link."""

    def __init__(self, root: Path) -> None:
        """Require a private operator-provisioned root and create its private events directory."""
        self._root = root
        self._events = root / "events"
        for path in (root, self._events):
            path.mkdir(mode=0o700, exist_ok=True)
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.geteuid():
                raise ValueError("Scanner event directories must be owner-only directories")
        _sync_directory(root.parent)
        _sync_directory(root)

    def put(self, event_id: str, body: bytes) -> None:
        """Install an event atomically and sync the directory before acknowledging it."""
        path = self._root / _event_key(event_id)
        with NamedTemporaryFile(dir=self._events, prefix=".incoming-") as staging:
            staging.write(body)
            staging.flush()
            os.fsync(staging.fileno())
            try:
                os.link(staging.name, path)
            except FileExistsError:
                self._verify_duplicate(path, body)
        _sync_directory(self._events)

    def _verify_duplicate(self, path: Path, body: bytes) -> None:
        """Require an exact, safe, bounded match without following a preexisting link."""
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode) or stream.read(MAX_BODY_BYTES + 1) != body:
                raise EventCollision


class S3Spool:
    """Write conditional, encrypted objects in a fixed private inbox namespace."""

    def __init__(self, client: Any, bucket: str, prefix: str = "") -> None:
        """Bind an injected client and an operator-selected safe object prefix."""
        if not bucket or (prefix and (len(prefix) > 512 or not _PREFIX.fullmatch(prefix))):
            raise ValueError("Invalid scanner event bucket or prefix")
        self._client, self._bucket, self._prefix = client, bucket, prefix

    def put(self, event_id: str, body: bytes) -> None:
        """Confirm an exact duplicate only after a definitive S3 precondition failure."""
        key = _event_key(event_id)
        key = f"{self._prefix}/{key}" if self._prefix else key
        destination = {"Bucket": self._bucket, "Key": key}
        try:
            self._client.put_object(
                **destination,
                Body=body,
                ContentType="application/json",
                IfNoneMatch="*",
                ServerSideEncryption="AES256",
                ChecksumSHA256=base64.b64encode(hashlib.sha256(body).digest()).decode(),
            )
        except ClientError as exc:
            if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 412:
                raise
            with closing(self._client.get_object(**destination)["Body"]) as existing:
                if existing.read(MAX_BODY_BYTES + 1) != body:
                    raise EventCollision from None


def configured_spool() -> EventSpool:
    """Select exactly one private spool from SCANNER_EVENT_DIR or SCANNER_EVENT_BUCKET."""
    directory = os.environ.get("SCANNER_EVENT_DIR")
    bucket = os.environ.get("SCANNER_EVENT_BUCKET")
    prefix = os.environ.get("SCANNER_EVENT_PREFIX", "")
    if bool(directory) == bool(bucket) or (directory and prefix):
        raise ValueError(
            "Configure either SCANNER_EVENT_DIR or SCANNER_EVENT_BUCKET with optional SCANNER_EVENT_PREFIX"
        )
    if directory:
        return LocalSpool(Path(directory))
    import boto3
    from botocore.config import Config

    assert bucket is not None
    return S3Spool(
        boto3.client("s3", config=Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 1})),
        bucket,
        prefix,
    )
