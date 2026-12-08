"""Exercise scanner checkpoint durability against a conditional in-memory S3 fixture."""

import base64
import hashlib
import io
import json
from pathlib import Path

import duckdb
import pytest
from analysis.pipeline import scanner_checkpoint
from analysis.pipeline.s3_store import S3Store
from analysis.pipeline.scanner_checkpoint import BLOCK, CheckpointError, ScannerCheckpoint
from botocore.exceptions import ClientError, EndpointConnectionError

ROOT = "runs/fixture/snapshot/scanner/v1"
LOCK = ROOT + "/writer.json"
POINTER = ROOT + "/checkpoint.json"


def _error(code: str, status: int) -> ClientError:
    """Build an S3 error with a detail the checkpoint must not expose."""
    return ClientError(
        {"Error": {"Code": code, "Message": "private"}, "ResponseMetadata": {"HTTPStatusCode": status}}, "test"
    )


class FakeS3:
    """Record object bytes and enforce the same preconditions as S3 for the test keys."""

    def __init__(self) -> None:
        """Initialize an empty S3 namespace and optional test faults."""
        self.objects: dict[str, bytes] = {}
        self.deny_missing = False
        self.denied: set[str] = set()
        self.reads: list[str] = []
        self.puts: list[tuple[str, dict]] = []
        self.parts: dict[tuple[str, str], list[bytes]] = {}
        self.aborted: list[str] = []

    def get_object(self, *, Bucket: str, Key: str) -> dict:
        """Return a fresh bounded body stream, or simulate an inaccessible key."""
        self.reads.append(Key)
        if Key in self.denied or (self.deny_missing and Key not in self.objects):
            raise _error("AccessDenied", 403)
        if Key not in self.objects:
            raise _error("NoSuchKey", 404)
        data = self.objects[Key]
        return {"Body": io.BytesIO(data), "ETag": self.etag(data), "ContentLength": len(data)}

    def list_objects_v2(self, *, Bucket: str, Prefix: str, MaxKeys: int) -> dict:
        """Expose only the exact control prefixes allowed by the scanner role."""
        assert Prefix in {LOCK, POINTER} and MaxKeys == 1
        return {"Contents": [{"Key": key} for key in self.objects if key.startswith(Prefix)][:1], "IsTruncated": False}

    def put_object(self, *, Bucket: str, Key: str, Body, **options) -> dict:
        """Enforce encryption, checksums and CAS, consuming file bodies in bounded chunks."""
        self.puts.append((Key, options))
        assert options["ServerSideEncryption"] == "AES256"
        if "IfNoneMatch" in options:
            assert options["IfNoneMatch"] == "*" and "IfMatch" not in options
            if Key in self.objects:
                raise _error("PreconditionFailed", 412)
        else:
            assert "IfMatch" in options
            if Key not in self.objects or options["IfMatch"] != self.etag(self.objects[Key]):
                raise _error("PreconditionFailed", 412)
        if isinstance(Body, bytes):
            assert not Key.endswith(".duckdb")
            data = Body
        else:
            data = b"".join(iter(lambda: Body.read(BLOCK), b""))
            assert len(data) == options["ContentLength"]
        assert options["ChecksumSHA256"] == base64.b64encode(hashlib.sha256(data).digest()).decode()
        self.objects[Key] = data
        return {"ETag": self.etag(data)}

    @staticmethod
    def etag(data: bytes) -> str:
        """Return an opaque quoted version token for distinctive fixture bytes."""
        return '"' + hashlib.sha256(data).hexdigest() + '"'

    def create_multipart_upload(self, *, Bucket, Key, ServerSideEncryption, ContentType, ChecksumAlgorithm) -> dict:
        """Start a distinct, encrypted SHA-256 multipart upload."""
        assert Key.endswith(".duckdb") and ServerSideEncryption == "AES256"
        assert ContentType == "application/octet-stream" and ChecksumAlgorithm == "SHA256"
        upload = "upload-fixture"
        self.parts[Key, upload] = []
        return {"UploadId": upload}

    def upload_part(self, *, Bucket, Key, UploadId, PartNumber, Body, ContentLength, ChecksumSHA256) -> dict:
        """Retain at most the declared part and require consecutive part numbers."""
        parts = self.parts[Key, UploadId]
        assert PartNumber == len(parts) + 1
        assert len(Body) == ContentLength <= scanner_checkpoint.PART_SIZE
        assert ChecksumSHA256 == base64.b64encode(hashlib.sha256(Body).digest()).decode()
        parts.append(Body)
        return {"ETag": self.etag(Body)}

    def complete_multipart_upload(self, *, Bucket, Key, UploadId, MultipartUpload, IfNoneMatch) -> dict:
        """Publish only a new object using the uploaded parts in verified order."""
        assert IfNoneMatch == "*"
        if Key in self.objects:
            raise _error("PreconditionFailed", 412)
        parts = self.parts.pop((Key, UploadId))
        assert MultipartUpload["Parts"] == [
            {
                "PartNumber": index,
                "ETag": self.etag(part),
                "ChecksumSHA256": base64.b64encode(hashlib.sha256(part).digest()).decode(),
            }
            for index, part in enumerate(parts, 1)
        ]
        self.objects[Key] = b"".join(parts)
        return {"ETag": self.etag(self.objects[Key])}

    def abort_multipart_upload(self, *, Bucket, Key, UploadId) -> dict:
        """Discard only parts belonging to the exact unfinished upload."""
        self.parts.pop((Key, UploadId), None)
        self.aborted.append(UploadId)
        return {}


def _checkpoint(s3: FakeS3) -> ScannerCheckpoint:
    """Start a fresh checkpoint client with no retained lock or pointer state."""
    return ScannerCheckpoint(S3Store(s3, "private-fixtures", "runs/fixture/snapshot"))


def test_checkpoint_restarts_and_conditionally_replaces_pointer(tmp_path: Path) -> None:
    """Create a checkpoint and read and replace it from independent writers."""
    s3 = FakeS3()
    s3.deny_missing = True
    first, restored = tmp_path / "first.duckdb", tmp_path / "restored.duckdb"
    original = b"synthetic journal" * (BLOCK // 8)
    first.write_bytes(original)

    with _checkpoint(s3).writer() as checkpoint:
        assert not checkpoint.restore(first)
        assert checkpoint.reference is None
        checkpoint.save(first)
        assert checkpoint.reference == json.loads(s3.objects[POINTER])
    old_pointer = s3.objects[POINTER]
    old_key = json.loads(old_pointer)["key"]
    with _checkpoint(s3).writer() as checkpoint:
        assert checkpoint.restore(restored)
        assert checkpoint.reference == json.loads(old_pointer)
        assert restored.read_bytes() == original
        assert restored.stat().st_mode & 0o777 == 0o600
        restored.write_bytes(b"second generation")
        checkpoint.save(restored)

    pointer_puts = [options for key, options in s3.puts if key == POINTER]
    assert pointer_puts[0]["IfNoneMatch"] == "*"
    assert pointer_puts[1]["IfMatch"] == s3.etag(old_pointer)
    assert s3.objects[old_key] == original
    assert s3.objects[json.loads(s3.objects[POINTER])["key"]] == b"second generation"
    assert json.loads(s3.objects[LOCK])["state"] == "idle"


@pytest.mark.parametrize("fault", [None, "part", "complete", "lost-completion"])
def test_multipart_snapshot_publishes_only_after_completion(tmp_path: Path, monkeypatch, fault: str | None) -> None:
    """Test multipart restore and failure without needing a multi-gigabyte fixture."""
    s3 = FakeS3()
    monkeypatch.setattr(scanner_checkpoint, "SINGLE_PUT_LIMIT", 10)
    monkeypatch.setattr(scanner_checkpoint, "PART_SIZE", 8)
    database = tmp_path / "journal.duckdb"
    database.write_bytes(b"initial")
    with _checkpoint(s3).writer() as checkpoint:
        assert not checkpoint.restore(database)
        checkpoint.save(database)
    before = s3.objects[POINTER]
    new = b"multipart test fixture"  # Two full parts plus a short tail.

    def fail(**kwargs) -> dict:
        """Simulate a write failure before completion or after losing its response."""
        if fault == "lost-completion":
            complete(**kwargs)
        raise EndpointConnectionError(endpoint_url="https://private.invalid")

    if fault:
        complete = s3.complete_multipart_upload
        monkeypatch.setattr(s3, "upload_part" if fault == "part" else "complete_multipart_upload", fail)
        with pytest.raises(CheckpointError, match="multipart upload failed"), _checkpoint(s3).writer() as checkpoint:
            assert checkpoint.restore(database)
            database.write_bytes(new)
            checkpoint.save(database)
        assert s3.objects[POINTER] == before
        assert s3.aborted == ["upload-fixture"] and not s3.parts
        assert sum(key.endswith(".duckdb") for key in s3.objects) == (2 if fault == "lost-completion" else 1)
        assert json.loads(s3.objects[LOCK])["state"] == "held"
        return

    with _checkpoint(s3).writer() as checkpoint:
        assert checkpoint.restore(database)
        database.write_bytes(new)
        checkpoint.save(database)
        assert checkpoint.reference["sha256"] == hashlib.sha256(new).hexdigest()
    assert s3.objects[POINTER] != before
    assert not s3.aborted and not s3.parts
    restored = tmp_path / "restored.duckdb"
    with _checkpoint(s3).writer() as checkpoint:
        assert checkpoint.restore(restored)
    assert restored.read_bytes() == new


def test_writer_contention_and_persistent_lock_after_interruption() -> None:
    """Block a concurrent writer and refuse any takeover after an interruption."""
    s3 = FakeS3()
    with pytest.raises(KeyboardInterrupt), _checkpoint(s3).writer():
        with pytest.raises(CheckpointError, match="held"), _checkpoint(s3).writer():
            pytest.fail("Concurrent writer acquired the lock")
        raise KeyboardInterrupt

    with pytest.raises(CheckpointError, match="held"), _checkpoint(s3).writer():
        pytest.fail("Interrupted writer's lock was stolen")
    assert json.loads(s3.objects[LOCK])["state"] == "held"


def test_open_but_checkpointed_duckdb_restores_on_restart(tmp_path: Path) -> None:
    """Verify the pre-POST checkpoint can save while a journal connection is idle."""
    s3 = FakeS3()
    source, target = tmp_path / "active.duckdb", tmp_path / "restarted.duckdb"
    with _checkpoint(s3).writer() as checkpoint:
        assert not checkpoint.restore(source)
        with duckdb.connect(str(source)) as db:
            db.execute("create table scanner_fixture as select 'dispatching' as state")
            db.execute("checkpoint")
            checkpoint.save(source)
            db.execute("update scanner_fixture set state = 'not yet saved'")

    with _checkpoint(s3).writer() as checkpoint:
        assert checkpoint.restore(target)
        with duckdb.connect(str(target), read_only=True) as db:
            assert db.execute("select state from scanner_fixture").fetchone() == ("dispatching",)


def test_writer_race_cannot_overwrite_new_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lose the first-writer race at the conditional PUT without entering the scope."""
    s3 = FakeS3()
    put = s3.put_object

    def competing_put(**kwargs) -> dict:
        """Create a competing held record immediately before the first PUT."""
        s3.objects[LOCK] = b'{"nonce":"other","state":"held"}'
        return put(**kwargs)

    monkeypatch.setattr(s3, "put_object", competing_put)
    with pytest.raises(CheckpointError, match="conditional write conflicted"), _checkpoint(s3).writer():
        pytest.fail("Writer entered after losing CAS")
    assert json.loads(s3.objects[LOCK])["nonce"] == "other"


def test_lost_lock_prevents_snapshot_or_release(tmp_path: Path) -> None:
    """Refuse to save under a stale owner and leave its replacement untouched."""
    s3 = FakeS3()
    replacement = b'{"nonce":"other","state":"held"}'
    database = tmp_path / "journal.duckdb"
    database.write_bytes(b"local journal")
    with pytest.raises(CheckpointError, match="lock was lost"), _checkpoint(s3).writer() as checkpoint:
        assert not checkpoint.restore(database)
        s3.objects[LOCK] = replacement
        checkpoint.save(database)
    assert s3.objects == {LOCK: replacement}


@pytest.mark.parametrize("fault", ["upload", "pointer"])
def test_failed_save_preserves_last_pointer_and_holds_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Do not release after an uncertain write, even if a caller catches the save error."""
    s3 = FakeS3()
    database = tmp_path / "journal.duckdb"
    database.write_bytes(b"version one")
    with _checkpoint(s3).writer() as checkpoint:
        assert not checkpoint.restore(database)
        checkpoint.save(database)
    before = s3.objects[POINTER]
    put = s3.put_object

    def faulted_put(**kwargs) -> dict:
        """Interrupt exactly the selected write without changing the old pointer."""
        if (fault == "upload" and kwargs["Key"].endswith(".duckdb")) or (
            fault == "pointer" and kwargs["Key"] == POINTER
        ):
            raise EndpointConnectionError(endpoint_url="https://private.invalid")
        return put(**kwargs)

    monkeypatch.setattr(s3, "put_object", faulted_put)
    with pytest.raises(CheckpointError, match="usable writer lock"), _checkpoint(s3).writer() as checkpoint:
        assert checkpoint.restore(database)
        database.write_bytes(b"version two")
        with pytest.raises(CheckpointError, match="uncertain"):
            checkpoint.save(database)

    assert s3.objects[POINTER] == before
    assert json.loads(s3.objects[LOCK])["state"] == "held"
    assert sum(key.endswith(".duckdb") for key in s3.objects) == (1 if fault == "upload" else 2)


@pytest.mark.parametrize("corruption", ["prefix", "hash", "length"])
def test_restore_rejects_corruption_without_replacing_local_database(tmp_path: Path, corruption: str) -> None:
    """Validate the namespace, digest, and length before exposing downloaded bytes."""
    s3 = FakeS3()
    snapshot = ROOT + "/snapshots/" + "a" * 32 + ".duckdb"
    remote = b"stored journal"
    s3.objects[snapshot] = remote
    s3.objects[POINTER] = json.dumps(
        {
            "key": "outside/" + snapshot if corruption == "prefix" else snapshot,
            "sha256": "0" * 64 if corruption == "hash" else hashlib.sha256(remote).hexdigest(),
            "bytes": len(remote) + (corruption == "length"),
        }
    ).encode()
    local = tmp_path / "local.duckdb"
    local.write_bytes(b"keep local state")
    with pytest.raises(CheckpointError), _checkpoint(s3).writer() as checkpoint:
        checkpoint.restore(local)
    if corruption == "prefix":
        assert set(s3.reads) <= {LOCK, POINTER}
    assert local.read_bytes() == b"keep local state"
    assert list(tmp_path.iterdir()) == [local]


def test_access_denied_is_not_a_missing_control_object() -> None:
    """A present but unreadable lock cannot be replaced as if it did not exist."""
    s3 = FakeS3()
    s3.objects[LOCK] = b"unreadable"
    s3.denied.add(LOCK)
    with (
        pytest.raises(CheckpointError, match=r"^S3 denied access to the scanner checkpoint$"),
        _checkpoint(s3).writer(),
    ):
        pytest.fail("Unreadable lock treated as absent")
    assert s3.puts == []


@pytest.mark.parametrize("change", ["wal", "file"])
def test_save_refuses_uncheckpointed_or_mutating_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Do not publish a pointer if a nonempty WAL exists or the source changes mid-upload."""
    s3 = FakeS3()
    database = tmp_path / "journal.duckdb"
    database.write_bytes(b"a local journal")
    if change == "wal":
        database.with_suffix(".duckdb.wal").write_bytes(b"pending transaction")
    else:
        put = s3.put_object

        def mutate_during_put(**kwargs) -> dict:
            """Change the database after the fake consumes the initial upload bytes."""
            response = put(**kwargs)
            if kwargs["Key"].endswith(".duckdb"):
                database.write_bytes(b"changed after reading")
            return response

        monkeypatch.setattr(s3, "put_object", mutate_during_put)

    with pytest.raises(CheckpointError, match="WAL|changed"), _checkpoint(s3).writer() as checkpoint:
        assert not checkpoint.restore(database)
        checkpoint.save(database)
    assert POINTER not in s3.objects
    assert json.loads(s3.objects[LOCK])["state"] == "held"
