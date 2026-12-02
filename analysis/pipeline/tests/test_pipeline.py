"""Public-contract tests for lossless source export and deterministic deduplication."""

import json
import shutil
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, BinaryIO, cast

import duckdb
import pyarrow as arrow
import pytest
from analysis.pipeline import bronze_export
from analysis.pipeline.bronze_export import SCHEMA, BronzeExport
from analysis.pipeline.dbt_runner import TABLES, DbtRunner, export_tables
from analysis.pipeline.langfuse_source import LangfuseSource
from analysis.pipeline.records import PROJECT_ID, Record, bronze_row, encoded, fingerprint
from analysis.pipeline.s3_store import S3Store
from analysis.pipeline.silver_dataset import SilverDataset
from analysis.pipeline.silver_rows import payload_row, payload_value
from analysis.pipeline.source_values import source_values
from analysis.pipeline.verification import inspect_parquet
from dlt.destinations import filesystem
from dlt.sources.helpers.rest_client import RESTClient
from pyarrow import parquet


def observation(identifier: str = "one", **values: Any) -> Record:
    """Construct an observation with nested and opaque source values.

    :param identifier: Observation identity.
    :param **values: Field overrides.
    :returns: Original JSON-compatible source record.
    """
    return {
        "projectId": PROJECT_ID,
        "id": identifier,
        "traceId": "trace",
        "environment": "vftts-v2",
        "sessionId": "vftts-v2",
        "startTime": "2026-11-25T00:00:00Z",
        "updatedAt": "2026-11-25T00:00:00Z",
        "metadata": {"long": "x" * 1000},
        "input": '{"message": "unchanged"}',
        "output": None,
        "unknownField": {"Unicode": "λ", "nested": [None, True, 10**30]},
        **values,
    }


class SourceClient:
    """Replay source pages while simulating the API's metadata expansion behavior."""

    def __init__(self, records: list[Record], pages: dict[str | None, Record] | None = None) -> None:
        """Retain source values and optional custom cursor pages.

        :param records: Source observation occurrences.
        :param pages: Optional responses indexed by cursor.
        """
        self.records, self.custom_pages = records, pages
        self.calls: list[tuple[str, Record]] = []

    def get(self, path: str, params: Record | None = None, **kwargs: Any) -> SimpleNamespace:
        """Return a requests-like response without external network traffic.

        :param path: Requested API path.
        :param params: Query parameters.
        :param **kwargs: Ignored HTTP options.
        :returns: Response with source JSON and original serialized bytes.
        """
        params = dict(params or {})
        self.calls.append((path, params))
        data = self.records if "environment" in params else []
        body: Record
        if path == "projects":
            body = {"data": [{"id": PROJECT_ID}]}
        elif path == "v2/metrics":
            filters = json.loads(params["query"])["filters"]
            count = len(self.records) if filters[-1]["column"] == "environment" else 0
            body = {"data": [{"count_count": count}]}
        elif self.custom_pages is not None and "environment" in params:
            body = self.custom_pages.get(params.get("cursor"), {"data": [], "meta": {}})
        else:
            data = json.loads(encoded(data))
            if "expandMetadata" not in params:
                for item in data:
                    item["metadata"] = {k: v[:200] if isinstance(v, str) else v for k, v in item["metadata"].items()}
            body = {"data": data, "meta": {}}
        return SimpleNamespace(json=lambda: body, content=encoded(body).encode(), raise_for_status=lambda: None)


class LocalS3:
    """Implement object I/O against a temporary directory for public pipeline tests."""

    def __init__(self, directory: Path) -> None:
        """Retain the isolated test bucket directory.

        :param directory: Temporary filesystem bucket.
        """
        self.directory = directory

    def get_paginator(self, name: str) -> "LocalS3":
        """Return the test object-listing interface.

        :param name: Requested paginator name.
        :returns: This test paginator.
        """
        return self

    def paginate(self, Bucket: str, Prefix: str) -> list[Record]:
        """List matching files as one complete object-store page.

        :param Bucket: Test bucket name.
        :param Prefix: Selected key prefix.
        :returns: One complete listing page.
        """
        return [
            {
                "Contents": [
                    {"Key": str(p.relative_to(self.directory))}
                    for p in self.directory.rglob("*")
                    if p.is_file() and str(p.relative_to(self.directory)).startswith(Prefix)
                ]
            }
        ]

    def put_object(self, Bucket: str, Key: str, Body: bytes, **kwargs: Any) -> None:
        """Save an object at its exact key.

        :param Bucket: Test bucket name.
        :param Key: Object key.
        :param Body: Original bytes.
        :param **kwargs: Ignored S3 options.
        """
        path = self.directory / Key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(Body)

    def get_object(self, Bucket: str, Key: str) -> dict[str, BinaryIO]:
        """Open a previously saved object.

        :param Bucket: Test bucket name.
        :param Key: Object key.
        :returns: Readable object body.
        """
        return {"Body": (self.directory / Key).open("rb")}

    def download_file(self, bucket: str, key: str, target: str) -> None:
        """Copy an object onto the test scratch disk.

        :param bucket: Test bucket name.
        :param key: Original object key.
        :param target: Local destination path.
        """
        shutil.copyfile(self.directory / key, target)

    def upload_file(self, source: str, bucket: str, key: str) -> None:
        """Publish a task-local file into the test bucket.

        :param source: Local file path.
        :param bucket: Test bucket name.
        :param key: Destination key.
        """
        self.put_object(bucket, key, Path(source).read_bytes())


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> S3Store:
    """Use real dlt/Parquet with isolated filesystem object storage.

    :param tmp_path: Temporary test directory.
    :param monkeypatch: Restored destination override.
    :returns: Local test bucket adapter.
    """
    directory = tmp_path / "bucket"
    directory.mkdir()
    store = S3Store(LocalS3(directory), "test", "runs/vftts-v2/test")
    monkeypatch.setattr(
        bronze_export, "filesystem", lambda **kwargs: filesystem(bucket_url=str(directory / store.prefix / "bronze"))
    )
    return store


def source(records: list[Record], pages: dict[str | None, Record] | None = None) -> LangfuseSource:
    """Build a fixture source using the production run contract.

    :param records: Source observation occurrences.
    :param pages: Optional responses indexed by cursor.
    :returns: Source using the isolated HTTP fixture.
    """
    client = cast(RESTClient, SourceClient(records, pages))
    return LangfuseSource(client, "vftts-v2", ("2026-11-25T00:00:00Z", "2026-11-26T00:00:00Z"))


def test_bronze_preserves_every_source_value_and_duplicate_occurrence(store: S3Store, tmp_path: Path) -> None:
    """Export original values and duplicates without truncation.

    :param store: Isolated artifact bucket.
    :param tmp_path: Temporary scratch directory.
    """
    records = [observation(input="λ" * 250_000), observation(), observation("retry")]
    exporter = BronzeExport(source(records), store, tmp_path / "export")
    manifest = exporter.run()
    paths = store.download(manifest["parquet_keys"], tmp_path / "read")
    actual = [json.loads(row["source_json"]) for path in paths for row in parquet.read_table(path).to_pylist()]
    assert actual == records
    assert manifest["records"] == manifest["metrics_records"] == 3
    assert all(manifest["fidelity"].values())
    assert exporter.run() == manifest


def test_silver_keeps_latest_revision_and_distinct_attempts(store: S3Store, tmp_path: Path) -> None:
    """Remove duplicate identities and retain distinct retry IDs.

    :param store: Isolated artifact bucket.
    :param tmp_path: Temporary scratch directory.
    """
    records = [observation(), observation(updatedAt="2026-11-25T02:00:00Z", output="new"), observation("retry")]
    BronzeExport(source(records), store, tmp_path / "export").run()
    result = SilverDataset(store, tmp_path / "silver").run()
    paths = store.download([result["parquet_key"], result["tables"]["int_payloads"]["key"]], tmp_path / "read")
    payloads = {row["payload_id"]: row for row in parquet.read_table(paths[1]).to_pylist()}
    actual = parquet.read_table(paths[0]).to_pylist()
    assert {row["observation_id"]: row["_source_sha256"] for row in actual} == {
        r["id"]: fingerprint(r) for r in records[1:]
    }
    assert {row["observation_id"]: reconstruct(row, payloads) for row in actual} == {
        r["id"]: {role: r[role] for role in ("input", "output") if role in r} for r in records[1:]
    }
    assert result["duplicates_removed"] == 1
    assert result["payloads_unchanged"] is True


def reconstruct(row: Record, payloads: dict[str, Record]) -> Record:
    """Recover original IO values from the normalized silver tables.

    :param row: Queryable silver observation.
    :param payloads: Content-addressed source values.
    :returns: Original IO including absent versus null payload fields.
    """
    record: Record = {}
    for role in ("input", "output"):
        if row["has_" + role]:
            record[role] = payload_value(payloads[row[role + "_payload_id"]])
    return record


@pytest.mark.parametrize("value", [None, "null", "", False, 0, 1.0, 10**30, {"λ": [1e-7, None, 10**30]}])
def test_payload_roundtrip_preserves_source_type(value: Any) -> None:
    """Keep opaque strings, nulls, large integers, and structured values distinct.

    :param value: Original JSON value to archive in the payload table.
    """
    payload = payload_row(value)
    actual = payload_value(payload)
    assert type(actual) is type(value)
    assert fingerprint(actual) == payload["payload_id"] == fingerprint(value)


def test_silver_tables_preserve_values_and_references(store: S3Store, tmp_path: Path) -> None:
    """Publish four linked tables that reconstruct every original source value.

    :param store: Isolated artifact bucket.
    :param tmp_path: Temporary scratch directory.
    """
    records = [
        observation("root", type="CHAIN", isRootObservation=True, input={"big": 10**30, "float": 1e-7}),
        observation("tool", type="TOOL", parentObservationId="root", metadata={"attributes.tool.name": "search"}),
        observation(
            "other-tool", type="SPAN", traceId="other", metadata={"attributes.openinference.span.kind": "TOOL"}
        ),
        observation("missing", type="SPAN"),
    ]
    del records[-1]["input"]
    BronzeExport(source(records), store, tmp_path / "export").run()
    before = {key: (store.client.directory / key).read_bytes() for key in store.keys("bronze/")}
    result = SilverDataset(store, tmp_path / "silver").run()
    assert result["schema_version"] == 3 and result["references_valid"]
    assert result["transform"] == "dbt-core/dbt-duckdb"
    assert {name: table["records"] for name, table in result["tables"].items()} == {
        "int_observations": 4,
        "int_traces": 2,
        "int_sessions": 1,
        "int_models": 0,
        "int_tools": 2,
        "int_payloads": len(
            {fingerprint(record[role]) for record in records for role in ("input", "output") if role in record}
        ),
        "int_tags": result["tables"]["int_tags"]["records"],
        "int_tag_assignments": result["tables"]["int_tag_assignments"]["records"],
    }
    database = store.download([result["database"]["key"]], tmp_path / "catalog")[0]
    with duckdb.connect(database, read_only=True) as connection:
        assert {row[0] for row in connection.execute("SHOW TABLES").fetchall()} == {
            "stg_langfuse",
            "int_observations",
            "int_traces",
            "int_tools",
            "int_payloads",
            "int_sessions",
            "int_models",
            "int_tags",
            "int_tag_assignments",
        }
        observations = connection.sql("FROM int_observations").arrow().read_all().to_pylist()
        payloads = {
            row["payload_id"]: row for row in connection.sql("FROM int_payloads").arrow().read_all().to_pylist()
        }
        assert {row["observation_id"]: reconstruct(row, payloads) for row in observations} == {
            r["id"]: {role: r[role] for role in ("input", "output") if role in r} for r in records
        }
        source_records = [
            json.loads(row[0]) for row in connection.sql("SELECT source_json FROM stg_langfuse").fetchall()
        ]
        assert sorted(source_records, key=lambda r: r["id"]) == sorted(records, key=lambda r: r["id"])
        assert all(row["_bronze_object_key"] in before for row in observations)
        assert all(
            name not in observations[0]
            for name in ("source_fields_json", "trace_name", "model", "metadata_json", "tags_json")
        )
    assert before == {key: (store.client.directory / key).read_bytes() for key in store.keys("bronze/")}
    published = store.keys("silver/")
    assert SilverDataset(store, tmp_path / "repeated").run() == result
    assert store.keys("silver/") == published


def test_dbt_metrics_preserve_units_and_price_evidence(store: S3Store, tmp_path: Path) -> None:
    """Keep reported zero, compute complete prices, and reject unsafe cache estimates.

    :param store: Isolated completed-snapshot storage.
    :param tmp_path: Task-local working directories.
    """
    records = [
        observation("reported", latency=0, inputCost=0, outputCost=0, totalCost=0, endTime="2026-11-25T00:00:02Z"),
        observation(
            "computed",
            inputUsage=3,
            outputUsage=2,
            inputPrice="0.000000000000000001",
            outputPrice="0.000000000000000002",
            endTime="2026-11-25T00:00:02Z",
            completionStartTime="2026-11-25T00:00:01Z",
        ),
        observation(
            "cache-unknown",
            inputUsage=100,
            inputPrice="0.1",
            outputUsage=0,
            outputPrice="0.2",
            usageDetails={"input": 100, "input_cached": 90},
        ),
        observation("cache-known", costDetails={"input": 0.1, "input_cached": 0.01, "output": 0.02}),
        observation("extra", inputCost=0.001, outputCost=0.002, totalPrice="0.004", costDetails={"flat": 0.004}),
        observation("flat", totalPrice="0.003"),
        observation("unknown"),
    ]
    BronzeExport(source(records), store, tmp_path / "export").run()
    report = SilverDataset(store, tmp_path / "silver").run()
    path = store.download([report["parquet_key"]], tmp_path / "read")[0]
    actual = {row["observation_id"]: row for row in parquet.read_table(path).to_pylist()}
    assert actual["reported"]["latency_seconds"] == 0 and actual["reported"]["total_cost_usd"] == 0
    assert actual["computed"]["latency_seconds"] == 2 and actual["computed"]["time_to_first_token_seconds"] == 1
    assert actual["computed"]["total_cost_usd"] == Decimal("0.000000000000000007")
    assert actual["cache-unknown"]["input_cost_usd"] is None and actual["cache-unknown"]["total_cost_usd"] is None
    assert actual["cache-known"]["total_cost_usd"] == Decimal("0.13")
    assert actual["extra"]["total_cost_usd"] == Decimal("0.007")
    assert actual["flat"]["total_cost_usd"] == Decimal("0.003")
    assert actual["unknown"]["total_cost_usd"] is None


def test_value_catalogs_share_definitions_and_scope_tags() -> None:
    """Normalize tool schemas and assign native tags once at trace scope."""
    definition = {
        "type": "function",
        "function": {"name": "search", "description": "Find", "parameters": {"type": "object"}},
    }
    record = observation(
        type="TOOL",
        modelParameters={"tools": [definition], "temperature": 0},
        tags=["research"],
        metadata={
            "attributes.tool.name": "search",
            "attributes.tool.description": "Find",
            "attributes.tool.parameters": {"type": "object"},
            "phase": "analysis",
        },
    )
    first, second = (
        source_values(record),
        source_values(observation("other", **{k: v for k, v in record.items() if k not in {"id", "projectId"}})),
    )
    assert first["configuration_payload_id"] == second["configuration_payload_id"]
    configuration = next(p for p in first["payloads"] if p["payload_id"] == first["configuration_payload_id"])
    assert "tools" not in json.loads(configuration["body"]) and json.loads(configuration["body"])["tool_ids"]
    assert any(t["entity_type"] == "trace" and t["entity_id"] == record["traceId"] for t in first["tags"])
    assert any(t["name"] == "phase" and t["entity_type"] == "observation" for t in first["tags"])


def test_failed_dbt_build_preserves_published_generation(
    store: S3Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Leave the previous completion manifest usable when a dbt test fails.

    :param store: Isolated snapshot storage.
    :param tmp_path: Task-local working directories.
    :param monkeypatch: Restored failing dbt dependency.
    """
    BronzeExport(source([observation()]), store, tmp_path / "export").run()
    previous = {"schema_version": 2, "status": "complete", "sentinel": "previous-generation"}
    store.put_json("silver/manifest.json", previous)

    def fail_build(self: DbtRunner) -> Record:
        """Simulate a dbt test failure before artifact publication.

        :param self: Runner whose build is forced to fail.
        :returns: No result because the stub always raises.
        :raises RuntimeError: Always, representing a rejected build.
        """
        raise RuntimeError("dbt data test failed")

    monkeypatch.setattr(DbtRunner, "build", fail_build)
    with pytest.raises(RuntimeError, match="dbt data test failed"):
        SilverDataset(store, tmp_path / "silver").run()
    assert store.get_json("silver/manifest.json") == previous
    assert store.keys("silver/v3/") == []


@pytest.mark.parametrize("violation", [{"environment": "other", "sessionId": "other"}, {"projectId": "other"}])
def test_source_rejects_scope_violations(violation: Record) -> None:
    """Reject observations outside the requested run or project.

    :param violation: Source fields that violate the selected scope.
    """
    with pytest.raises(ValueError, match="outside"):
        list(source([observation(**violation)]).pages("core", set(), 10))


def test_source_continues_after_empty_cursor_page() -> None:
    """A short or empty page is not completion while a cursor exists."""
    records = [observation(sessionId="")]
    pages: dict[str | None, Record] = {
        None: {"data": [], "meta": {"cursor": "next"}},
        "next": {"data": records, "meta": {}},
    }
    inventory, keys = source(records, pages).inventory()
    assert sum(inventory.values()) == 1
    assert keys == {"long"}


def test_source_rejects_repeated_cursor() -> None:
    """Stop a broken source paginator instead of creating an infinite export."""
    page = {"data": [], "meta": {"cursor": "same"}}
    with pytest.raises(ValueError, match="did not advance"):
        list(source([], {None: page, "same": page}).pages("core", set(), 10))


def test_bronze_withholds_completion_when_source_changes(
    store: S3Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Withhold completion when the source changes during export.

    :param store: Isolated artifact bucket.
    :param tmp_path: Temporary scratch directory.
    :param monkeypatch: Restored source inventory override.
    """
    selected = source([observation()])
    original = selected.inventory
    calls: list[bool] = []

    def inventory() -> tuple[Counter[str], set[str]]:
        """Simulate a revision disappearing after extraction.

        :returns: Initial inventory followed by an empty inventory.
        """
        values, keys = original()
        if calls:
            values.clear()
        calls.append(True)
        return values, keys

    monkeypatch.setattr(selected, "inventory", inventory)
    with pytest.raises(ValueError, match="completion manifest withheld"):
        BronzeExport(selected, store, tmp_path / "export").run()
    assert store.keys("bronze/manifest.json") == []


def test_verifier_rejects_changed_payload(tmp_path: Path) -> None:
    """Detect altered fields in otherwise valid Parquet.

    :param tmp_path: Temporary scratch directory.
    """
    row = bronze_row(observation(), 0)
    row["source_json"] = encoded(observation(output="tampered"))
    path = tmp_path / "corrupt.parquet"
    parquet.write_table(arrow.Table.from_pylist([row], schema=SCHEMA), path)
    with pytest.raises(ValueError, match="differs"):
        inspect_parquet([str(path)])


def test_deduplication_scopes_identity_to_project(tmp_path: Path) -> None:
    """Keep an observation ID reused by a different project.

    :param tmp_path: Temporary scratch directory.
    """
    records = [observation(), observation(projectId="other")]
    path = tmp_path / "bronze.parquet"
    parquet.write_table(arrow.Table.from_pylist([bronze_row(r, i) for i, r in enumerate(records)], schema=SCHEMA), path)
    result = DbtRunner(tmp_path / "dbt", {str(path): "runs/test/bronze.parquet"}).build()
    assert result["records"] == 2


def test_verifier_rejects_changed_revision_index(tmp_path: Path) -> None:
    """Reject an altered revision index before selecting a winner.

    :param tmp_path: Temporary scratch directory.
    """
    row = bronze_row(observation(), 0)
    row["updated_at"] = "2099-01-01T00:00:00Z"
    path = tmp_path / "corrupt-index.parquet"
    parquet.write_table(arrow.Table.from_pylist([row], schema=SCHEMA), path)
    with pytest.raises(ValueError, match="differs"):
        inspect_parquet([str(path)])


def test_bronze_rejects_partial_snapshot(store: S3Store, tmp_path: Path) -> None:
    """Reject appending another source copy to a partial snapshot.

    :param store: Isolated artifact bucket.
    :param tmp_path: Temporary scratch directory.
    """
    store.put("bronze/source_pages/000000.json.gz", b"partial", "application/gzip")
    with pytest.raises(ValueError, match="Incomplete snapshot"):
        BronzeExport(source([observation()]), store, tmp_path / "export").run()


def test_silver_writes_large_payloads_with_limited_memory(tmp_path: Path) -> None:
    """Write a dataset larger than DuckDB's memory budget without losing rows.

    :param tmp_path: Temporary input, output, and spill directory.
    """
    source_path = tmp_path / "large.parquet"
    with parquet.ParquetWriter(source_path, SCHEMA, compression="zstd") as writer:
        for offset in range(0, 10_000, 250):
            rows = [
                bronze_row(observation(str(number), input="synthetic memory probe " * 2300), number)
                for number in range(offset, offset + 250)
            ]
            writer.write_table(arrow.Table.from_pylist(rows, schema=SCHEMA))
    output = tmp_path / "output"
    output.mkdir()
    with duckdb.connect() as connection:
        connection.execute("SET memory_limit = '384MB'")
        connection.execute("SET threads = 1")
        connection.read_parquet(str(source_path)).create_view("int_observations")
        for name in TABLES:
            if name != "int_observations":
                connection.execute(f"CREATE TABLE {name} AS SELECT 1 AS id LIMIT 0")
        export_tables(connection, output)
    assert inspect_parquet([str(output / "int_observations.parquet")])["count"] == 10_000
