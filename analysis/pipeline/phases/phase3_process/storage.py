"""Access private local or S3 phase artifacts without replacing immutable objects."""

import base64
import hashlib
import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Protocol
from urllib.parse import urlsplit

from botocore.exceptions import ClientError


class Storage(Protocol):
    """Private hierarchical artifact storage."""

    def keys(self, prefix: str) -> Iterator[str]:
        """Yield keys under the given prefix."""

    def read(self, key: str, limit: int) -> bytes | None:
        """Read at most the stated limit, or return None if absent."""

    def write(self, key: str, source: Path) -> bool:
        """Copy a file once, returning False if another object already exists."""


class LocalStorage:
    """Store objects in an operator-controlled private directory."""

    def __init__(self, root: Path) -> None:
        """Bind a private directory, creating it on first write.

        :param root: Local spool directory.
        """
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        """Resolve an internal key and refuse links outside the store."""
        path = self.root / key
        if not path.resolve().is_relative_to(self.root) or path != path.resolve():
            raise ValueError("Invalid private storage location")
        return path

    def keys(self, prefix: str) -> Iterator[str]:
        """Yield file names in one prefix directory."""
        directory = self._path(prefix)
        if directory.is_dir():
            yield from (str(path.relative_to(self.root)) for path in sorted(directory.iterdir()) if path.is_file())

    def read(self, key: str, limit: int) -> bytes | None:
        """Read a local object with a hard size cap."""
        try:
            with self._path(key).open("rb") as stream:
                body = stream.read(limit + 1)
        except FileNotFoundError:
            return None
        if len(body) > limit:
            raise ValueError("Private scanner object exceeds its size limit")
        return body

    def write(self, key: str, source: Path) -> bool:
        """Install a private, durable object atomically if it does not exist."""
        target = self._path(key)
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent) as staging, source.open("rb") as incoming:
            shutil.copyfileobj(incoming, staging)
            staging.flush()
            os.fsync(staging.fileno())
            try:
                os.link(staging.name, target)
            except FileExistsError:
                return False
        descriptor = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        return True


class S3Storage:
    """Store immutable objects in a configured private, encrypted S3 prefix."""

    def __init__(self, client: Any, bucket: str, prefix: str) -> None:
        """Bind an injected S3 client and namespace.

        :param client: boto3 S3 client or fake.
        :param bucket: Private bucket name.
        :param prefix: Object prefix, without trailing slash.
        """
        self.client, self.bucket, self.prefix = client, bucket, prefix

    def keys(self, prefix: str) -> Iterator[str]:
        """Yield S3 keys relative to the configured private namespace."""
        pages = self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, Prefix=f"{self.prefix}/{prefix}"
        )
        for page in pages:
            for item in page.get("Contents", []):
                yield item["Key"].removeprefix(f"{self.prefix}/")

    def read(self, key: str, limit: int) -> bytes | None:
        """Read a bounded S3 object and close its body even on failure."""
        try:
            result = self.client.get_object(Bucket=self.bucket, Key=f"{self.prefix}/{key}")
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in {"NoSuchKey", "404", "NotFound"}:
                return None
            raise
        body = result["Body"]
        try:
            content = body.read(limit + 1)
        finally:
            body.close()
        if len(content) > limit:
            raise ValueError("Private scanner object exceeds its size limit")
        return content

    def write(self, key: str, source: Path) -> bool:
        """Upload once with encryption and an end-to-end checksum."""
        with source.open("rb") as stream:
            checksum = base64.b64encode(hashlib.file_digest(stream, "sha256").digest()).decode()
            stream.seek(0)
            try:
                self.client.put_object(
                    Bucket=self.bucket,
                    Key=f"{self.prefix}/{key}",
                    Body=stream,
                    ContentType="application/json" if key.endswith(".json") else "application/octet-stream",
                    IfNoneMatch="*",
                    ChecksumSHA256=checksum,
                    ServerSideEncryption="AES256",
                )
            except ClientError as error:
                if error.response.get("Error", {}).get("Code") in {"PreconditionFailed", "412"}:
                    return False
                raise
        return True


def open_storage(location: str) -> Storage:
    """Open an explicit local path or S3 prefix without contacting other hosts.

    :param location: Local directory or s3://bucket/nonempty-prefix.
    :returns: Selected private storage implementation.
    """
    if not location.startswith("s3://"):
        return LocalStorage(Path(location))
    import boto3

    uri = urlsplit(location)
    prefix = uri.path.strip("/")
    if not uri.netloc or not prefix or uri.query or uri.fragment or set(prefix.split("/")) & {"", ".", ".."}:
        raise ValueError("Supply a private S3 bucket and prefix")
    return S3Storage(boto3.client("s3"), uri.netloc, prefix)
