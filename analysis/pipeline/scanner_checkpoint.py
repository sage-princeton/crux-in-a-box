"""Store scanner journals under a permanent, conditional S3 writer lock."""

import base64
import hashlib
import json
import os
import re
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, BinaryIO, Self
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError

from .s3_store import S3Store

BLOCK = 1024 * 1024
MAX_METADATA = 8 * 1024
SINGLE_PUT_LIMIT = 5 * 1024**3
MAX_SNAPSHOT = 200 * 1024**3  # Fargate's task scratch capacity; callers still need disk headroom.
PART_SIZE = 32 * BLOCK  # At most 6,400 parts at the configured maximum snapshot size.
MAX_PARTS = 10_000


class CheckpointError(RuntimeError):
    """An S3 checkpoint or exclusive-writer operation did not complete safely."""


def _etag(response: dict) -> str:
    """Extract the opaque S3 version validator without stripping its quotes."""
    value = response.get("ETag")
    if not isinstance(value, str) or not value or value == "*":
        raise CheckpointError("S3 did not return a usable checkpoint ETag")
    return value


def _status(error: ClientError) -> tuple[str, int | None]:
    """Return sanitized S3 error classification metadata only."""
    return error.response.get("Error", {}).get("Code", ""), error.response.get("ResponseMetadata", {}).get(
        "HTTPStatusCode"
    )


def _check_wal(database: Path) -> None:
    """Refuse a journal with uncheckpointed DuckDB state beside it."""
    try:
        size = database.with_name(database.name + ".wal").stat().st_size
    except FileNotFoundError:
        return
    if size:
        raise CheckpointError("DuckDB journal has a nonempty WAL; checkpoint it first")


def _signature(stat: os.stat_result) -> tuple[int, ...]:
    """Identify the open file and detect ordinary mutations or replacement."""
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class ScannerCheckpoint:
    """Hold one non-expiring writer and publish immutable encrypted journal snapshots."""

    def __init__(self, store: S3Store) -> None:
        """Bind the dedicated scanner namespace beneath the supplied private store."""
        self._store = store
        self._root = f"{store.prefix}/scanner/v1" if store.prefix else "scanner/v1"
        self._lock_key = f"{self._root}/writer.json"
        self._pointer_key = f"{self._root}/checkpoint.json"
        self._lock_etag: str | None = None
        self._owner: str | None = None
        self._pointer_etag: str | None = None
        self._reference: dict[str, str | int] | None = None
        self._restored = False
        self._blocked = False

    @property
    def reference(self) -> dict[str, str | int] | None:
        """Return a copy of the last successfully restored or saved immutable snapshot reference."""
        return None if self._reference is None else self._reference.copy()

    @contextmanager
    def writer(self) -> Iterator[Self]:
        """Acquire exclusive ownership and release by CAS after a graceful exit.

        Interrupted actions and uncertain checkpoint writes leave the lock held.
        Recovery requires proof the old task stopped before an operator CAS.
        No lock is deleted, expired, or stolen here.
        """
        if self._owner is not None:
            raise CheckpointError("Scanner writer is not reentrant")
        existing = self._read_json(self._lock_key)
        previous = None
        if existing is not None:
            record, previous = existing
            if record.get("state") != "idle" or not isinstance(record.get("nonce"), str):
                raise CheckpointError("Scanner writer lock is held or invalid; operator recovery may be required")
        owner = uuid4().hex
        self._lock_etag = self._put_json(self._lock_key, {"state": "held", "nonce": owner}, previous)
        self._owner = owner
        self._pointer_etag, self._restored, self._blocked = None, False, False
        self._reference = None
        try:
            try:
                yield self
            except Exception:
                if not self._blocked:
                    self._release()
                raise
            else:
                self._release()
        finally:
            self._owner, self._lock_etag = None, None

    def _release(self) -> None:
        """Mark a verified held generation idle, giving the idle version its own unique ETag."""
        self._assert_writer()
        self._put_json(self._lock_key, {"state": "idle", "nonce": uuid4().hex}, self._lock_etag)

    def restore(self, database: Path) -> bool:
        """Restore the current journal atomically after validating length and SHA-256.

        :returns: False only when the checkpoint pointer is absent.
        """
        self._assert_writer()
        if self._restored:
            raise CheckpointError("Scanner checkpoint has already been restored by this writer")
        pointer = self._read_json(self._pointer_key)
        if pointer is None:
            self._restored = True
            return False
        record, etag = pointer
        key, digest, size = self._snapshot_fields(record)
        _check_wal(database)
        self._download(database, key, digest, size)
        self._pointer_etag, self._restored = etag, True
        self._reference = {"key": key, "sha256": digest, "bytes": size}
        return True

    def save(self, database: Path) -> None:
        """Upload a closed or idle checkpointed journal and conditionally publish its pointer."""
        self._assert_writer()
        if not self._restored:
            raise CheckpointError("Restore the scanner checkpoint before saving")
        # A failed save may leave the caller's local journal ahead of the remote
        # pointer. Keep the writer held even if the caller catches the error.
        try:
            record = self._upload(database)
            self._assert_writer()
            self._pointer_etag = self._put_json(self._pointer_key, record, self._pointer_etag)
            self._reference = record
        except BaseException:
            self._blocked = True
            raise

    def _assert_writer(self) -> None:
        """Verify the live S3 lock before using or releasing the checkpoint."""
        if self._owner is None or self._lock_etag is None or self._blocked:
            raise CheckpointError("Scanner checkpoint does not have a usable writer lock")
        expected = ({"state": "held", "nonce": self._owner}, self._lock_etag)
        try:
            if self._read_json(self._lock_key) != expected:
                raise CheckpointError("Scanner writer lock was lost")
        except BaseException:
            self._blocked = True
            raise

    def _get(self, key: str) -> dict | None:
        """Fetch an exact key, treating only a confirmed missing object as absent."""
        try:
            return self._store.client.get_object(Bucket=self._store.bucket, Key=key)
        except ClientError as error:
            code, status = _status(error)
            if code in {"NoSuchKey", "NotFound", "404"} and status in {None, 404}:
                return None
            if code == "AccessDenied" or status == 403:
                if key in {self._lock_key, self._pointer_key} and self._control_is_absent(key):
                    return None
                raise CheckpointError("S3 denied access to the scanner checkpoint") from None
            raise CheckpointError("S3 scanner checkpoint read failed") from None
        except BotoCoreError:
            raise CheckpointError("S3 scanner checkpoint read failed") from None

    def _control_is_absent(self, key: str) -> bool:
        """Check exact control-key existence when a scoped S3 GET returns 403."""
        try:
            response = self._store.client.list_objects_v2(Bucket=self._store.bucket, Prefix=key, MaxKeys=1)
        except (ClientError, BotoCoreError):
            raise CheckpointError("Could not verify scanner checkpoint existence after S3 denied access") from None
        # Any nonempty response is treated conservatively as not absent, including
        # an unexpected key sharing the same prefix.
        return not response.get("Contents") and response.get("IsTruncated") is False

    def _read_json(self, key: str) -> tuple[dict, str] | None:
        """Read bounded metadata and the exact ETag for the same object version."""
        response = self._get(key)
        if response is None:
            return None
        try:
            with closing(response["Body"]) as stream:
                payload = stream.read(MAX_METADATA + 1)
            if len(payload) > MAX_METADATA:
                raise ValueError("Oversized metadata")
            data = json.loads(payload)
        except (ValueError, BotoCoreError, OSError):
            raise CheckpointError("Invalid S3 scanner checkpoint metadata") from None
        if not isinstance(data, dict):
            raise CheckpointError("Invalid S3 scanner checkpoint metadata")
        return data, _etag(response)

    def _put(self, key: str, previous: str | None, **kwargs: Any) -> dict:
        """Issue an encrypted conditional PUT and stop on an uncertain write."""
        condition = {"IfNoneMatch": "*"} if previous is None else {"IfMatch": previous}
        try:
            return self._store.client.put_object(
                Bucket=self._store.bucket, Key=key, ServerSideEncryption="AES256", **condition, **kwargs
            )
        except ClientError as error:
            code, status = _status(error)
            if status in {409, 412} or code in {"PreconditionFailed", "ConditionalRequestConflict"}:
                raise CheckpointError("S3 scanner checkpoint conditional write conflicted") from None
            if code == "AccessDenied" or status == 403:
                raise CheckpointError("S3 denied access to the scanner checkpoint") from None
            raise CheckpointError(
                "S3 scanner checkpoint write failed or is uncertain; inspect before recovery"
            ) from None
        except (BotoCoreError, OSError):
            raise CheckpointError("S3 scanner checkpoint write is uncertain; inspect before recovery") from None

    def _put_json(self, key: str, record: dict, previous: str | None) -> str:
        """Publish one control object with an explicit checksum and conditional ETag."""
        data = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
        return _etag(
            self._put(
                key,
                previous,
                Body=data,
                ContentType="application/json",
                ChecksumSHA256=base64.b64encode(hashlib.sha256(data).digest()).decode(),
            )
        )

    def _snapshot_fields(self, record: dict) -> tuple[str, str, int]:
        """Validate that the pointer names only an immutable snapshot in this namespace."""
        key, digest, size = record.get("key"), record.get("sha256"), record.get("bytes")
        prefix = re.escape(f"{self._root}/snapshots/")
        if (
            not isinstance(key, str)
            or not re.fullmatch(prefix + r"[0-9a-f]{32}\.duckdb", key)
            or not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or type(size) is not int
            or not 0 < size <= MAX_SNAPSHOT
        ):
            raise CheckpointError("Invalid S3 scanner checkpoint snapshot pointer")
        return key, digest, size

    def _download(self, database: Path, key: str, expected: str, size: int) -> None:
        """Stream and verify a mode-0600 staging file before replacing the local journal."""
        response = self._get(key)
        if response is None:
            raise CheckpointError("S3 scanner checkpoint snapshot is missing")
        digest, copied = hashlib.sha256(), 0
        temporary = None
        try:
            with closing(response["Body"]) as stream:
                if response.get("ContentLength") != size:
                    raise CheckpointError("S3 scanner checkpoint snapshot length does not match")
                with NamedTemporaryFile(dir=database.parent, prefix=".scanner-", delete=False) as output:
                    temporary = Path(output.name)
                    while chunk := stream.read(BLOCK):
                        copied += len(chunk)
                        if copied > size:
                            raise CheckpointError("S3 scanner checkpoint snapshot length does not match")
                        digest.update(chunk)
                        output.write(chunk)
            if copied != size or digest.hexdigest() != expected:
                raise CheckpointError("S3 scanner checkpoint snapshot checksum or length does not match")
            _check_wal(database)
            self._assert_writer()
            temporary.replace(database)
        except (BotoCoreError, OSError):
            raise CheckpointError("Could not restore the scanner checkpoint snapshot") from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _upload(self, database: Path) -> dict[str, str | int]:
        """Hash and upload a stable database file without buffering it in memory."""
        key = f"{self._root}/snapshots/{uuid4().hex}.duckdb"
        _check_wal(database)
        with database.open("rb") as stream:
            initial = _signature(os.fstat(stream.fileno()))
            size = initial[2]
            if not 0 < size <= MAX_SNAPSHOT:
                raise CheckpointError("DuckDB journal size is outside the scanner checkpoint range")
            if size > SINGLE_PUT_LIMIT:
                digest = self._multipart_upload(key, stream, size)
            else:
                checksum = hashlib.file_digest(stream, "sha256")
                stream.seek(0)
                if _signature(os.fstat(stream.fileno())) != initial:
                    raise CheckpointError("DuckDB journal changed while preparing the checkpoint")
                self._put(
                    key,
                    None,
                    Body=stream,
                    ContentLength=size,
                    ContentType="application/octet-stream",
                    ChecksumSHA256=base64.b64encode(checksum.digest()).decode(),
                )
                digest = checksum.hexdigest()
            if _signature(os.fstat(stream.fileno())) != initial or _signature(database.stat()) != initial:
                raise CheckpointError("DuckDB journal changed during checkpoint upload")
        _check_wal(database)
        return {"key": key, "sha256": digest, "bytes": size}

    def _multipart_upload(self, key: str, stream: BinaryIO, size: int) -> str:
        """Stream an encrypted, create-only snapshot, aborting incomplete uploads on failure."""
        count = (size + PART_SIZE - 1) // PART_SIZE
        if count > MAX_PARTS:
            raise CheckpointError("DuckDB journal exceeds the S3 multipart part limit")
        client = self._store.client
        destination = {"Bucket": self._store.bucket, "Key": key}
        upload_id = None
        complete = False
        digest = hashlib.sha256()
        try:
            upload_id = client.create_multipart_upload(
                **destination,
                ContentType="application/octet-stream",
                ServerSideEncryption="AES256",
                ChecksumAlgorithm="SHA256",
            )["UploadId"]
            parts: list[dict] = []
            for number in range(1, count + 1):
                length = min(PART_SIZE, size - (number - 1) * PART_SIZE)
                part = stream.read(length)
                if len(part) != length:
                    raise CheckpointError("DuckDB journal changed during checkpoint upload")
                digest.update(part)
                checksum = base64.b64encode(hashlib.sha256(part).digest()).decode()
                response = client.upload_part(
                    **destination,
                    UploadId=upload_id,
                    PartNumber=number,
                    Body=part,
                    ContentLength=length,
                    ChecksumSHA256=checksum,
                )
                parts.append({"PartNumber": number, "ETag": _etag(response), "ChecksumSHA256": checksum})
                del part
            self._assert_writer()
            client.complete_multipart_upload(
                **destination,
                UploadId=upload_id,
                MultipartUpload={"Parts": parts},
                IfNoneMatch="*",
            )
            complete = True
        except (ClientError, BotoCoreError, OSError, KeyError):
            raise CheckpointError("S3 scanner multipart upload failed or is uncertain") from None
        finally:
            if upload_id is not None and not complete:
                with suppress(ClientError, BotoCoreError, OSError):
                    client.abort_multipart_upload(**destination, UploadId=upload_id)
        return digest.hexdigest()
