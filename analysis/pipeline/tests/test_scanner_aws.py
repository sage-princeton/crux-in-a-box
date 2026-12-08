"""Run scanner worker stages against synthetic Silver and in-memory S3."""

import argparse
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import duckdb
import pytest
from analysis.pipeline import scanner_aws
from analysis.pipeline.s3_store import S3Store
from analysis.pipeline.scanner_router import RouterError
from analysis.pipeline.tests.test_scanner import FakeRouter, prepare_fixture
from analysis.pipeline.tests.test_scanner_checkpoint import POINTER, FakeS3

SCOPE = "runs/fixture/snapshot"
SILVER_MANIFEST = f"{SCOPE}/silver/manifest.json"
SILVER_KEY = f"{SCOPE}/silver/v{scanner_aws.SILVER_VERSION}/analysis.duckdb"
PAPER_KEY = f"{SCOPE}/{scanner_aws.PAPER_KEY}"
ARGS = ["--run-slug", "fixture", "--snapshot", "snapshot"]
SUBMIT = ("--allow-log-egress",)


class WorkerS3(FakeS3):
    """Materialize the fake Silver object using the same API as the worker."""

    def download_file(self, bucket: str, key: str, destination: str) -> None:
        """Write only the exact Silver artifact to the worker's scratch path.

        :param bucket: Isolated fixture bucket.
        :param key: Manifest-pinned Silver object key.
        :param destination: Worker scratch file.
        """
        assert bucket == "private-fixtures" and key == SILVER_KEY
        Path(destination).write_bytes(self.objects[key])


class Stages:
    """Call stage entry points with mock AWS and router dependencies."""

    def __init__(self, tmp_path: Path) -> None:
        """Install synthetic input data and create a mock-only worker scope.

        :param tmp_path: Temporary test root.
        """
        silver, _ = prepare_fixture(tmp_path)
        data = silver.read_bytes()
        self.s3 = WorkerS3()
        self.s3.deny_missing = True
        self.s3.objects[SILVER_KEY] = data
        self.s3.objects[SILVER_MANIFEST] = json.dumps(
            {
                "status": "complete",
                "run_slug": "fixture",
                "schema_version": scanner_aws.SILVER_VERSION,
                "database": {"key": SILVER_KEY, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()},
            }
        ).encode()
        self.s3.objects[PAPER_KEY] = (
            b'run = "tabpfn"\ntitle = "Example"\nauthors = ["Fixture"]\nabstract = "Synthetic abstract."\n'
        )
        self.store = S3Store(self.s3, "private-fixtures", SCOPE)
        self.workspace = tmp_path / "scratch"
        self.router = FakeRouter()
        self.router_factory = Mock(return_value=self.router)

    def run(self, stage: str, *flags: str) -> dict:
        """Run one validated stage with fresh checkpoint state.

        :param stage: Worker stage name.
        :param *flags: Additional stage-specific flags.
        :returns: Sanitized stage outcome.
        """
        args = scanner_aws.parse_args([stage, *ARGS, *flags])
        return self.execute(args)

    def execute(self, args: argparse.Namespace) -> dict:
        """Invoke the worker runtime with explicit mock dependencies.

        :param args: Stage namespace, optionally malformed for defensive tests.
        :returns: Sanitized stage outcome.
        """
        return scanner_aws.run_stage(
            args, self.store, router_factory=self.router_factory, workspace_root=self.workspace
        )

    def plan(self) -> dict:
        """Seal the synthetic source with the catalog.

        :returns: Plan outcome and request count.
        """
        return self.run("plan", "--catalog-run", "tabpfn")

    def restore_local(self, local: Path) -> None:
        """Copy the exact pointed-to journal bytes into a local test database.

        :param local: Destination under the test's temporary directory.
        """
        pointer = json.loads(self.s3.objects[POINTER])
        local.write_bytes(self.s3.objects[pointer["key"]])


@pytest.fixture(autouse=True)
def forbid_aws(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any accidental AWS client construction fail before network I/O.

    :param monkeypatch: Fixture used to replace the shared boto3 client factory.
    """
    monkeypatch.setattr(scanner_aws.boto3, "client", Mock(side_effect=AssertionError("unexpected AWS client")))


def test_seal_submit_poll_and_publish_after_dbt_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run separate stage invocations and publish a verified terminal manifest.

    :param tmp_path: Isolated input, journal, and scratch space.
    :param monkeypatch: Fixture used to spy on the dbt gate.
    """
    stages = Stages(tmp_path)
    assert stages.plan() == {"work_items": 10, "reused_plan": False}
    sealed_pointer = stages.s3.objects[POINTER]
    reads = stages.s3.reads.count(PAPER_KEY)
    assert stages.plan() == {"work_items": 10, "reused_plan": True}
    assert stages.s3.objects[POINTER] == sealed_pointer
    stages.router_factory.assert_not_called()
    assert stages.run("submit", *SUBMIT) == {"dispatched": 10}
    assert stages.run("submit", *SUBMIT) == {"dispatched": 0}
    assert len(stages.router.batches) == 2
    assert stages.run("poll") == {"reconciled": 10}
    assert stages.run("poll") == {"reconciled": 0}
    assert sorted(stages.router.polled) == sorted(stages.router.batches)
    assert stages.s3.reads.count(PAPER_KEY) == reads == 1
    gate = Mock(side_effect=RuntimeError("fixture dbt gate failed"))
    monkeypatch.setattr(scanner_aws, "check_scanner", gate)
    with pytest.raises(RuntimeError, match="dbt gate failed"):
        stages.run("export")
    assert not any("/exports/" in key for key in stages.s3.objects)
    gate.side_effect = None
    published = stages.run("export")
    assert gate.call_count == 2
    assert published["status"] == "complete"
    manifest = json.loads(stages.s3.objects[published["manifest_key"]])
    assert manifest["coverage"]["requests"] == 10
    assert manifest["coverage"]["status"] == "terminal"
    assert manifest["checkpoint"] == json.loads(stages.s3.objects[POINTER])
    assert {"int_windows", "int_scan_batches", "int_scan_batch_items"} <= manifest["tables"].keys()
    for table in manifest["tables"].values():
        data = stages.s3.objects[table["key"]]
        assert len(data) == table["bytes"] and hashlib.sha256(data).hexdigest() == table["sha256"]
    export_writes = [key for key, _ in stages.s3.puts if "/exports/" in key]
    assert export_writes[-1] == published["manifest_key"]
    assert stages.router_factory.call_count == 4


def test_interrupted_post_has_durable_claim_and_is_never_replayed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lose one acknowledgement after acceptance and prove later stages never retry it.

    :param tmp_path: Isolated fixture root.
    :param monkeypatch: Fixture used to replace the mock provider POST.
    """
    stages = Stages(tmp_path)
    stages.plan()
    submit = stages.router.submit
    during_post = tmp_path / "during-post.duckdb"

    def lose_ack(model: str, items: list[dict]) -> str:
        """Verify the pre-POST checkpoint before simulating a lost acknowledgement.

        :param model: Pinned route of the interrupted POST.
        :param items: Ordered batch items that may already have been accepted.
        :returns: No receipt, because this simulated response was lost.
        :raises RouterError: A mock POST with an ambiguous outcome.
        """
        stages.restore_local(during_post)
        with duckdb.connect(str(during_post), read_only=True) as db:
            assert db.execute("select state, item_count from int_scan_batches").fetchone() == (
                "dispatching",
                len(items),
            )
        submit(model, items)
        raise RouterError("fixture lost acknowledgement", possibly_submitted=True)

    with monkeypatch.context() as patch:
        patch.setattr(stages.router, "submit", lose_ack)
        with pytest.raises(RouterError, match="lost acknowledgement"):
            stages.run("submit", *SUBMIT, "--max-items", "1")
    (unknown_batch,) = stages.router.batches
    unknown_key = stages.router.batches[unknown_batch][1][0]["custom_id"]
    assert stages.run("submit", *SUBMIT) == {"dispatched": 9}
    assert stages.run("submit", *SUBMIT) == {"dispatched": 0}
    assert sum(item["custom_id"] == unknown_key for _, items in stages.router.batches.values() for item in items) == 1
    assert stages.run("poll") == {"reconciled": 9}
    assert unknown_batch not in stages.router.polled
    local = tmp_path / "final.duckdb"
    stages.restore_local(local)
    with duckdb.connect(str(local), read_only=True) as db:
        assert db.execute("select state, remote_batch_id from int_scan_batches where state='unknown'").fetchall() == [
            ("unknown", None)
        ]


@pytest.mark.parametrize("fault", ["wrong-scope", "no-egress", "wrong-key", "wrong-digest", "new-digest"])
def test_submit_rejects_unapproved_scope_or_source_before_router(tmp_path: Path, fault: str) -> None:
    """Fail closed on runtime scope, approval, and Silver identity violations.

    :param tmp_path: Isolated fixture root.
    :param fault: Scope, consent, or source integrity error to inject.
    """
    stages = Stages(tmp_path)
    stages.plan()
    before = stages.s3.objects[POINTER]
    args = scanner_aws.parse_args(["submit", *ARGS, *SUBMIT])
    if fault == "wrong-scope":
        args.snapshot = "other"
    elif fault == "no-egress":
        args.allow_log_egress = False
    elif fault == "wrong-key":
        manifest = json.loads(stages.s3.objects[SILVER_MANIFEST])
        manifest["database"]["key"] = "runs/other/snapshot/silver/v3/analysis.duckdb"
        stages.s3.objects[SILVER_MANIFEST] = json.dumps(manifest).encode()
    else:
        data = stages.s3.objects[SILVER_KEY]
        stages.s3.objects[SILVER_KEY] = bytes([data[0] ^ 1]) + data[1:]
        if fault == "new-digest":
            manifest = json.loads(stages.s3.objects[SILVER_MANIFEST])
            manifest["database"]["sha256"] = hashlib.sha256(stages.s3.objects[SILVER_KEY]).hexdigest()
            stages.s3.objects[SILVER_MANIFEST] = json.dumps(manifest).encode()
    with pytest.raises(scanner_aws.WorkerError):
        stages.execute(args)
    stages.router_factory.assert_not_called()
    assert stages.s3.objects[POINTER] == before


def test_submit_requires_sealed_plan_and_replan_cannot_change_catalog(tmp_path: Path) -> None:
    """Send nothing without a checkpoint and reject a different catalog after sealing.

    :param tmp_path: Isolated fixture root.
    """
    stages = Stages(tmp_path)
    with pytest.raises(scanner_aws.WorkerError, match="Plan the scanner snapshot"):
        stages.run("submit", *SUBMIT)
    assert POINTER not in stages.s3.objects
    stages.plan()
    before = stages.s3.objects[POINTER]
    with pytest.raises(scanner_aws.WorkerError, match="selected sealed plan"):
        stages.run("plan", "--catalog-run", "vftts")
    assert stages.s3.objects[POINTER] == before
    stages.router_factory.assert_not_called()
