"""Test Silver v2 publication and PI deltas without AWS or Langfuse access."""

import io
import json
import shutil
import sys
from hashlib import sha256
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import duckdb
import pytest
from analysis import launch_pipeline
from analysis.pipeline import __main__ as pipeline
from analysis.pipeline import silver_enrichment
from analysis.pipeline.dbt_runner import TABLES
from analysis.pipeline.records import fingerprint
from analysis.pipeline.s3_store import S3Store
from analysis.pipeline.silver_enrichment import MANIFEST, SilverEnrichment, artifact
from analysis.pipeline.threads import THREAD_TABLES
from analysis.pipeline.turns import TURN_TABLES, parse_snapshot

RUN = "mllm-misuse-full-v3"
PREFIX = f"runs/{RUN}/snapshot"
DATABASE = f"{PREFIX}/silver/v3/analysis.duckdb"
PUBLISHED = f"{RUN}.duckdb"


class MemoryS3:
    """Track object writes and simulate a failed upload without using AWS."""

    def __init__(self) -> None:
        """Initialize an empty object store and write log."""
        self.objects: dict[tuple[str, str], bytes] = {}
        self.writes: list[tuple[str, str]] = []
        self.metadata: dict[tuple[str, str], dict[str, str]] = {}
        self.fail_on = ""

    def get_object(self, Bucket: str, Key: str) -> dict[str, io.BytesIO]:
        """Read an object body from memory.

        :param Bucket: Source bucket name.
        :param Key: Exact object key.
        :returns: An S3-style response with a readable body.
        """
        return {"Body": io.BytesIO(self.objects[Bucket, Key])}

    def put_object(self, Bucket: str, Key: str, Body: bytes, **kwargs: Any) -> None:
        """Record a private destination write, or simulate an upload failure.

        :param Bucket: Destination bucket name.
        :param Key: Exact object key.
        :param Body: Uploaded content.
        :param **kwargs: S3 request options, including encryption.
        :raises RuntimeError: The requested key matches the simulated failure.
        """
        assert Bucket == "v2"
        assert kwargs["ServerSideEncryption"] == "AES256"
        if self.fail_on and Key.endswith(self.fail_on):
            raise RuntimeError("simulated upload failure")
        self.objects[Bucket, Key] = Body
        self.writes.append((Bucket, Key))
        self.metadata[Bucket, Key] = kwargs.get("Metadata", {})

    def download_file(self, bucket: str, key: str, target: str) -> None:
        """Stage source bytes at the local download path.

        :param bucket: Source bucket name.
        :param key: Exact object key.
        :param target: Local download path.
        """
        assert bucket == "current"
        Path(target).write_bytes(self.objects[bucket, key])

    def upload_file(self, source: str, bucket: str, key: str, ExtraArgs: dict[str, Any]) -> None:
        """Publish a binary artifact with the requested encryption options.

        :param source: Local artifact path.
        :param bucket: Destination bucket name.
        :param key: Exact object key.
        :param ExtraArgs: Options forwarded by the managed uploader.
        """
        self.put_object(bucket, key, Path(source).read_bytes(), **ExtraArgs)


@pytest.fixture
def s3(tmp_path: Path) -> MemoryS3:
    """Set up a verified synthetic Silver database and its completion manifest.

    :param tmp_path: Isolated test directory.
    :returns: An object store containing the source database and manifest.
    """
    first = {"role": "user", "content": "<research_context>first\n<resource_status>\n# Current task"}
    fresh = {"role": "user", "content": "<research_context>second\n<resource_status>"}
    summary = {"role": "user", "content": "# Previous conversation summary\n\nSummary"}
    repeated = {"type": "function_call", "name": "test"}
    tool = {"type": "function", "name": "test"}
    path = tmp_path / "original.duckdb"
    with duckdb.connect(str(path), config={"storage_compatibility_version": "v1.1.0"}) as db:
        db.execute("""
            create table int_observations (
                project_id varchar, observation_id varchar, trace_id varchar, session_id varchar,
                name varchar, type varchar, parent_observation_id varchar, start_time timestamptz,
                end_time timestamptz, level varchar, model_key varchar, input_usage bigint,
                output_usage bigint, input_payload_id varchar, output_payload_id varchar
            );
            create table int_payloads (payload_id varchar, body varchar);
            insert into int_observations
                (project_id, observation_id, trace_id, session_id, name, type, parent_observation_id)
            values ('p', 'pi_a', 'a', 'same', 'pi', 'AGENT', null), ('p', 'turn_a', 'a', 'same', 'turn', 'SPAN', 'pi_a'),
                   ('p', 'pi_b', 'b', 'same', 'pi', 'AGENT', null), ('p', 'turn_b', 'b', 'same', 'turn', 'SPAN', 'pi_b'),
                   ('p', 'pi_c', 'c', null, 'pi', 'AGENT', null), ('p', 'turn_c', 'c', null, 'turn', 'SPAN', 'pi_c'),
                   ('p', 'delegate', 'b', 'same', 'delegate', 'AGENT', null),
                   ('p', 'other_turn', 'b', 'same', 'turn', 'SPAN', 'delegate');
            create table stg_langfuse as select 1 as original_row;
            create table int_tags (tag_id varchar, namespace varchar, name varchar, value_type varchar, value_json varchar);
            create table int_tag_assignments (project_id varchar, entity_type varchar, entity_id varchar,
                                              tag_id varchar, origin varchar);
            create table int_traces (project_id varchar, trace_id varchar, trace_name varchar, release varchar,
                                     selected_start_time timestamptz, selected_end_time timestamptz,
                                     observation_count bigint, tool_call_count bigint, selected_root_count bigint,
                                     coverage_scope varchar);
            insert into int_traces values
                ('p', 'a', 'main', 'release1', to_timestamp(1), to_timestamp(4), 6, 2, 1, 'selected_observations'),
                ('p', 'b', null, null, to_timestamp(5), to_timestamp(8), 6, 1, 1, 'selected_observations');
            create table int_sessions (project_id varchar, session_id varchar, selected_start_time timestamptz,
                                       selected_end_time timestamptz, observation_count bigint, trace_count bigint,
                                       coverage_scope varchar);
            insert into int_sessions values
                ('p', 'same', to_timestamp(1), to_timestamp(8), 12, 2, 'selected_observations'),
                ('q', 'same', null, null, 1, 1, 'selected_observations');
        """)
        for name in ("int_models", "int_tools"):
            db.execute(f"create table {name} as select 1 as original_row")
        db.executemany(
            "insert into int_payloads values (?, ?)",
            [
                ("r1", json.dumps({"messages": [first, repeated, repeated], "tools": [tool, tool]})),
                ("gap", "null"),
                ("r2", json.dumps({"messages": [summary, {"name": "test", "type": "function_call"}, fresh]})),
                ("r3", json.dumps({"messages": [summary, repeated, repeated, fresh]})),
            ],
        )
        db.execute("""
            insert into int_observations
            select 'p', id, trace, session, name, 'GENERATION', parent,
                   to_timestamp(n), to_timestamp(n + 0.5), level, null, usage, null, payload, 'out'
            from (values
                ('r1', 'a', 'same', 'response', 'turn_a', 1, 'DEFAULT', 30, 'r1'),
                ('gap', 'a', 'same', 'response', 'turn_a', 2, 'ERROR', 0, 'gap'),
                ('c1', 'a', 'same', 'compaction:pi', 'turn_a', 3, 'DEFAULT', 20, null),
                ('c2', 'a', 'same', 'compaction:pi', 'turn_a', 4, 'ERROR', 20, null),
                ('r2', 'b', 'same', 'response', 'turn_b', 5, 'DEFAULT', 30, 'r2'),
                ('r3', 'b', 'same', 'response', 'turn_b', 6, 'DEFAULT', 30, 'r3'),
                ('separate', 'c', null, 'response', 'turn_c', 7, 'DEFAULT', 30, 'r3'),
                ('unrelated', 'b', 'same', 'response', 'other_turn', 8, 'DEFAULT', 30, 'r3')
            ) as fixture(id, trace, session, name, parent, n, level, usage, payload);
        """)
    client = MemoryS3()
    client.objects["current", DATABASE] = path.read_bytes()
    manifest = {
        "status": "complete",
        "run_slug": RUN,
        "schema_version": 3,
        "database": {"key": DATABASE, **artifact(path)},
    }
    client.objects["current", f"{PREFIX}/{MANIFEST}"] = json.dumps(manifest).encode()
    return client


def enrichment(s3: MemoryS3, scratch: Path) -> SilverEnrichment:
    """Bind the enrichment to mock source and destination buckets.

    :param s3: Isolated object store.
    :param scratch: Work directory for staged artifacts.
    :returns: The job configured to read and write through the fixture store.
    """
    return SilverEnrichment(S3Store(s3, "current", PREFIX), "v2", scratch)


def test_publish_v2_snapshot(s3: MemoryS3, tmp_path: Path) -> None:
    """Publish all enriched relations in one standalone file and preserve source lineage.

    :param s3: Synthetic source snapshot.
    :param tmp_path: Local scratch directory.
    """
    stage = tmp_path / "stage"
    assert enrichment(s3, stage).run() == PUBLISHED
    assert s3.writes == [("v2", PUBLISHED)]
    manifest = json.loads(s3.objects["current", f"{PREFIX}/{MANIFEST}"])
    assert s3.metadata["v2", PUBLISHED] == {
        "source-bucket": "current",
        "source-manifest-key": f"{PREFIX}/{MANIFEST}",
        "source-manifest-sha256": fingerprint(manifest),
        "source-database-key": DATABASE,
        "source-database-sha256": manifest["database"]["sha256"],
    }
    original = tmp_path / "original.duckdb"
    assert original.read_bytes() == s3.objects["current", DATABASE]
    results = json.loads((stage / "dbt" / "target" / "run_results.json").read_text())["results"]
    assert {r["unique_id"]: r["status"] for r in results if r["unique_id"].startswith("test.")} == {
        "test.crux_silver_v2.thread_membership": "pass",
        "test.crux_silver_v2.turn_references": "pass",
    }
    dimension_columns = {
        "int_traces": ["project_id", "trace_id", "trace_name", "release", "coverage_scope"],
        "int_sessions": ["project_id", "session_id", "coverage_scope"],
        "int_threads": ["project_id", "thread_kind", "source_id", "thread_id"],
    }
    relocated = tmp_path / "renamed.duckdb"
    relocated.write_bytes(s3.objects["v2", PUBLISHED])
    with duckdb.connect(str(relocated), read_only=True) as db:
        assert {row[0] for row in db.sql("show tables").fetchall()} == {
            "stg_langfuse",
            *TABLES,
            *THREAD_TABLES,
            *TURN_TABLES,
            "int_turn_messages",
        }
        db.execute(f"attach '{str(original).replace("'", "''")}' as original_snapshot (read_only)")
        for name, columns in dimension_columns.items():
            assert db.table(name).columns == columns
        for name in ("stg_langfuse", *TABLES):
            columns_sql = ", ".join(dimension_columns[name]) if name in dimension_columns else "*"
            source = f"select {columns_sql} from original_snapshot.{name}"
            assert db.sql(f"(from {name}) except all ({source})").fetchall() == []
            assert db.sql(f"({source}) except all (from {name})").fetchall() == []
        assert db.sql("""
            select t.observation_id, s.thread_kind, s.source_id
            from int_turns t join int_thread_observations m using (project_id, observation_id, thread_id)
            join int_threads s using (project_id, thread_id) order by t.start_time
        """).fetchall() == [(name, "pi_session", "same") for name in ("r1", "gap", "r2", "r3")] + [
            ("separate", "pi_trace", "c")
        ]
        assert db.sql("""
            select observation_id, usable_turn_number, snapshot_status, previous_observation_id,
                   compared_observation_id, skipped_snapshots, compaction_observation_ids,
                   baseline_item_count, new_item_count, retained_item_count, removed_item_count
            from int_turns order by start_time
        """).fetchall() == [
            ("r1", 1, "usable", None, None, 0, [], 3, 0, 0, None),
            ("gap", None, "null_payload", "r1", None, None, None, None, None, None, None),
            ("r2", 2, "usable", "gap", "r1", 1, ["c1"], 0, 0, 1, 2),
            ("r3", 3, "usable", "r2", "r2", 0, [], 0, 1, 2, 0),
            ("separate", 1, "usable", None, None, 0, [], 4, 0, 0, None),
        ]
        assert db.sql("""
            select item_position, item_class, body from int_turn_messages
            where observation_id = 'r3' order by item_position
        """).fetchall()[1:3] == [
            (2, "retained", '{"name":"test","type":"function_call"}'),
            (3, "new", '{"name":"test","type":"function_call"}'),
        ]
        assert db.execute("""
            select input_payload_id, output_payload_id, length(tool_ids), tool_ids[1] = tool_ids[2]
            from int_turns where observation_id = 'r1'
        """).fetchone() == ("r1", "out", 2, True)


@pytest.mark.parametrize("bad_input", ["incomplete", "wrong-key", "bad-digest", "bad-size", "bad-db"])
def test_reject_invalid_source(s3: MemoryS3, tmp_path: Path, bad_input: str) -> None:
    """Stop before any destination writes when the source is invalid or unverified.

    :param s3: Synthetic source snapshot.
    :param tmp_path: Local scratch directory.
    :param bad_input: Which source assertion should fail.
    """
    key = ("current", f"{PREFIX}/{MANIFEST}")
    manifest = json.loads(s3.objects[key])
    if bad_input == "incomplete":
        manifest["status"] = "partial"
    elif bad_input == "wrong-key":
        manifest["database"]["key"] = "runs/another/snapshot/silver/v3/analysis.duckdb"
    elif bad_input == "bad-digest":
        manifest["database"]["sha256"] = "0" * 64
    elif bad_input == "bad-size":
        manifest["database"]["bytes"] -= 1
    else:
        invalid = b"not a database"
        s3.objects["current", DATABASE] = invalid
        manifest["database"].update(bytes=len(invalid), sha256=sha256(invalid).hexdigest())
    s3.objects[key] = json.dumps(manifest).encode()
    expected = duckdb.IOException if bad_input == "bad-db" else ValueError
    with pytest.raises(expected):
        enrichment(s3, tmp_path / "stage").run()
    assert not s3.writes


def test_dbt_failure_blocks_publication(s3: MemoryS3, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject inconsistent turn references before uploading any v2 artifacts.

    :param s3: Synthetic source snapshot.
    :param tmp_path: Local scratch directory.
    :param monkeypatch: Test override for the turn stager.
    """
    stage_turns = silver_enrichment.add_turns

    def corrupt_turn_reference(db: duckdb.DuckDBPyConnection) -> None:
        """Stage a turn with a body reference missing from its dictionary.

        :param db: Private database in the synthetic phase 3 job.
        """
        stage_turns(db)
        db.execute("delete from int_turn_tools")

    monkeypatch.setattr(silver_enrichment, "add_turns", corrupt_turn_reference)
    with pytest.raises(RuntimeError, match=r"(?s)dbt build failed:.*turn_references"):
        enrichment(s3, tmp_path / "stage").run()
    assert not s3.writes


def test_failed_upload_keeps_previous_database(s3: MemoryS3, tmp_path: Path) -> None:
    """Retain the previous object until a retry publishes the replacement database.

    :param s3: Synthetic source snapshot.
    :param tmp_path: Local scratch directory.
    """
    key = ("v2", PUBLISHED)
    previous = s3.objects["current", DATABASE]
    previous_metadata = {"source-manifest-key": f"runs/{RUN}/previous-snapshot/{MANIFEST}"}
    s3.objects[key] = previous
    s3.metadata[key] = previous_metadata
    s3.fail_on = f"{RUN}.duckdb"
    with pytest.raises(RuntimeError, match="simulated upload failure"):
        enrichment(s3, tmp_path / "failed").run()
    assert s3.writes == []
    assert s3.objects[key] == previous
    assert s3.metadata[key] == previous_metadata
    s3.fail_on = ""
    enrichment(s3, tmp_path / "retry").run()
    assert s3.writes == [key]
    assert s3.objects[key] != previous
    assert s3.metadata[key]["source-manifest-key"] == f"{PREFIX}/{MANIFEST}"


def test_enrich_empty_turn_tables(s3: MemoryS3, tmp_path: Path) -> None:
    """Publish valid empty turn tables for snapshots with no ordinary PI responses.

    :param s3: Synthetic source snapshot.
    :param tmp_path: Local scratch directory.
    """
    path = tmp_path / "empty.duckdb"
    shutil.copyfile(tmp_path / "original.duckdb", path)
    with duckdb.connect(str(path)) as db:
        db.execute("delete from int_observations where name = 'response'")
    s3.objects["current", DATABASE] = path.read_bytes()
    key = ("current", f"{PREFIX}/{MANIFEST}")
    manifest = json.loads(s3.objects[key])
    manifest["database"].update(artifact(path))
    s3.objects[key] = json.dumps(manifest).encode()
    published_key = enrichment(s3, tmp_path / "stage").run()
    path = tmp_path / "published.duckdb"
    path.write_bytes(s3.objects["v2", published_key])
    with duckdb.connect(str(path), read_only=True) as db:
        assert [db.execute(f"select count(*) from {name}").fetchone() for name in TURN_TABLES] == [(0,), (0,), (0,)]


def test_reject_same_bucket(tmp_path: Path) -> None:
    """Reject an in-place rewrite before issuing any object requests.

    :param tmp_path: Local scratch directory.
    """
    store = S3Store(MemoryS3(), "current", PREFIX)
    with pytest.raises(ValueError, match="distinct buckets"):
        SilverEnrichment(store, store.bucket, tmp_path)


@pytest.mark.parametrize("stage", ["3", "enrich"])
def test_enrich_command(
    s3: MemoryS3, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], stage: str
) -> None:
    """Run the container entrypoint without source dates or a Langfuse credential request.

    :param s3: Synthetic source snapshot.
    :param monkeypatch: Temporary replacement for AWS and process settings.
    :param capsys: Captured command output.
    :param stage: Numbered phase or legacy alias.
    """
    monkeypatch.setattr(sys, "argv", ["pipeline", stage, "--run-slug", RUN, "--snapshot", "snapshot"])
    monkeypatch.setenv("ARTIFACT_BUCKET", "current")
    monkeypatch.setenv("SILVER_V2_BUCKET", "v2")
    client = Mock(return_value=s3)
    monkeypatch.setattr(pipeline.boto3, "client", client)
    pipeline.main()
    client.assert_called_once_with("s3")
    assert json.loads(capsys.readouterr().out)["artifacts"] == f"s3://v2/{PUBLISHED}"
    assert s3.writes == [("v2", PUBLISHED)]


def test_launcher_reports_phase_3_database(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Report the expected file URI when ECS accepts a phase 3 task.

    :param monkeypatch: Temporary replacement for arguments, Terraform, and ECS.
    :param capsys: Captured launcher output.
    """
    config = {
        "enrichment_task_definition": "enrichment-task-def",
        "silver_v2_bucket": "v2",
        "region": "test-region",
        "cluster": "cluster",
        "log_group": "log-group",
        "subnet": "subnet",
        "security_group": "security-group",
    }
    monkeypatch.setattr(sys, "argv", ["launcher", "3", "--run-slug", RUN, "--snapshot", "snapshot"])
    run = Mock(return_value=Mock(stdout=json.dumps({"configuration": {"value": config}})))
    monkeypatch.setattr(launch_pipeline.subprocess, "run", run)
    client = Mock()
    client.run_task.return_value = {"tasks": [{"taskArn": "task"}]}
    monkeypatch.setattr(launch_pipeline.boto3, "client", Mock(return_value=client))
    launch_pipeline.main()
    assert json.loads(capsys.readouterr().out)["artifacts"] == f"s3://v2/{PUBLISHED}"


@pytest.mark.parametrize(
    "payload,status",
    [
        (None, "missing_payload"),
        ("no JSON", "invalid_json"),
        ("null", "null_payload"),
        ("[]", "unsupported_messages"),
        ('{"messages": [null]}', "unsupported_messages"),
        ('{"messages": []}', "usable"),
    ],
)
def test_snapshot_status(payload: str | None, status: str) -> None:
    """Distinguish missing or malformed requests from a valid empty request.

    :param payload: Captured request body.
    :param status: Expected snapshot status.
    """
    assert parse_snapshot(payload) == (status, [] if status == "usable" else None, None)
