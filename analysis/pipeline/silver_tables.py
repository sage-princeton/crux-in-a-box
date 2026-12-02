"""Build linked silver tables and a portable DuckDB catalog from verified winners."""

import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import duckdb
import pyarrow as arrow
from pyarrow import parquet

from .records import Record, fingerprint
from .silver_rows import OBSERVATION_SCHEMA, PAYLOAD_SCHEMA, observation_row, payload_row, payload_value

TABLES = ("observations", "traces", "tools", "payloads")
STORAGE_VERSION = "v1.1.0"


def rows(path: Path) -> Iterator[Record]:
    """Stream bounded batches from a task-local Parquet artifact.

    :param path: Existing Parquet file.
    :yields: Decoded rows without loading the complete dataset into memory.
    """
    for batch in parquet.ParquetFile(path).iter_batches(batch_size=32):
        yield from batch.to_pylist()


class SilverTables:
    """Own lossless projection, relational checks, and four-table publication files."""

    def __init__(self, directory: Path, bronze_keys: dict[str, str]) -> None:
        """Bind local outputs and verified source-file provenance.

        :param directory: Task-local output and catalog directory.
        :param bronze_keys: Downloaded filename to original S3 key mapping.
        """
        self.directory, self.bronze_keys = directory, bronze_keys
        self.payload_ids: set[str] = set()
        self.observation_hashes: Counter[str] = Counter()

    def _write_source_tables(self, source: Path) -> None:
        """Stream winning observations and unique payload values into Parquet.

        :param source: Deduplicated source envelopes with original file names.
        """
        with (
            parquet.ParquetWriter(
                self.directory / "observations.parquet", OBSERVATION_SCHEMA, compression="zstd"
            ) as observations,
            parquet.ParquetWriter(self.directory / "payloads.parquet", PAYLOAD_SCHEMA, compression="zstd") as payloads,
        ):
            for batch in parquet.ParquetFile(source).iter_batches(batch_size=32):
                observation_rows, payload_rows = [], []
                for envelope in batch.to_pylist():
                    record = json.loads(envelope["source_json"])
                    row = observation_row(record, envelope, self.bronze_keys[envelope["filename"]])
                    observation_rows.append(row)
                    self.observation_hashes[fingerprint(row)] += 1
                    for role in ("input", "output"):
                        if role not in record:
                            continue
                        value = payload_row(record[role])
                        if value["payload_id"] not in self.payload_ids:
                            self.payload_ids.add(value["payload_id"])
                            payload_rows.append(value)
                observations.write_table(arrow.Table.from_pylist(observation_rows, schema=OBSERVATION_SCHEMA))
                if payload_rows:
                    payloads.write_table(arrow.Table.from_pylist(payload_rows, schema=PAYLOAD_SCHEMA))

    def _derive_tables(self, connection: duckdb.DuckDBPyConnection) -> None:
        """Materialize tool calls and selected-observation trace context.

        :param connection: Writable portable DuckDB catalog.
        """
        connection.execute("""
            CREATE TABLE tools AS SELECT
                project_id, observation_id AS tool_call_id, observation_id, trace_id, parent_observation_id,
                coalesce(json_extract_string(metadata_json, '$."attributes.tool.name"'), name) AS tool_name,
                json_extract_string(metadata_json, '$."attributes.tool.description"') AS description,
                json_extract_string(metadata_json, '$."attributes.tool.parameters"') AS parameters_json,
                start_time, end_time, level, status_message, input_payload_id, output_payload_id,
                bronze_object_key, source_row, source_sha256
            FROM observations WHERE is_tool
        """)
        connection.execute("""
            CREATE TABLE traces AS SELECT project_id, trace_id,
                first(trace_name ORDER BY try_cast(updated_at AS TIMESTAMPTZ) DESC NULLS LAST,
                      source_sha256 DESC, source_row DESC) FILTER (WHERE trace_name IS NOT NULL) AS trace_name,
                first(session_id ORDER BY try_cast(updated_at AS TIMESTAMPTZ) DESC NULLS LAST,
                      source_sha256 DESC, source_row DESC) FILTER (WHERE session_id IS NOT NULL) AS session_id,
                first(environment ORDER BY try_cast(updated_at AS TIMESTAMPTZ) DESC NULLS LAST,
                      source_sha256 DESC, source_row DESC) AS environment,
                first(user_id ORDER BY try_cast(updated_at AS TIMESTAMPTZ) DESC NULLS LAST,
                      source_sha256 DESC, source_row DESC) FILTER (WHERE user_id IS NOT NULL) AS user_id,
                min(try_cast(start_time AS TIMESTAMPTZ)) AS selected_start_time,
                max(try_cast(end_time AS TIMESTAMPTZ)) AS selected_end_time,
                count(*) AS observation_count, count_if(is_tool) AS tool_call_count,
                count_if(is_root) AS selected_root_count,
                'selected_observations' AS coverage_scope
            FROM observations GROUP BY project_id, trace_id
        """)

    def _verify(self, connection: duckdb.DuckDBPyConnection) -> None:
        """Reject altered rows, payload values, or broken relational references.

        :param connection: Materialized catalog used for relational checks.
        :raises ValueError: Projection differs from source or references are missing.
        """
        actual = Counter(fingerprint(row) for row in rows(self.directory / "observations.parquet"))
        if actual != self.observation_hashes:
            raise ValueError("Silver observation values changed during materialization")
        payload_ids: set[str] = set()
        for row in rows(self.directory / "payloads.parquet"):
            value = payload_value(row)
            if (
                fingerprint(value) != row["payload_id"]
                or row["payload_id"] in payload_ids
                or type(value).__name__ != row["value_type"]
                or len(row["body"].encode()) != row["byte_length"]
            ):
                raise ValueError("Silver payload value or uniqueness check failed")
            payload_ids.add(row["payload_id"])
        if payload_ids != self.payload_ids:
            raise ValueError("Silver payload coverage differs from source")
        missing = connection.sql("""
            SELECT count(*) FROM observations o
            LEFT JOIN payloads i ON o.input_payload_id=i.payload_id
            LEFT JOIN payloads p ON o.output_payload_id=p.payload_id
            LEFT JOIN traces t USING (project_id, trace_id)
            WHERE (o.has_input AND i.payload_id IS NULL) OR (o.has_output AND p.payload_id IS NULL)
               OR t.trace_id IS NULL
        """).fetchall()[0][0]
        tool_count = connection.sql("SELECT count(*) FROM tools").fetchall()[0][0]
        expected_tools = connection.sql("SELECT count(*) FROM observations WHERE is_tool").fetchall()[0][0]
        missing_tools = connection.sql("""
            SELECT count(*) FROM tools t LEFT JOIN observations o USING (project_id, observation_id)
            WHERE o.observation_id IS NULL
        """).fetchall()[0][0]
        trace_records = connection.sql("SELECT sum(observation_count) FROM traces").fetchall()[0][0]
        if missing or missing_tools or tool_count != expected_tools or trace_records != self.observation_hashes.total():
            raise ValueError("Silver table references or tool coverage are incomplete")

    def build(self, source: Path) -> Record:
        """Create, verify, and inventory Parquet tables plus a portable database.

        :param source: Verified winning source observations.
        :returns: Local artifact paths, row counts, and SHA-256 checksums.
        """
        self.directory.mkdir(parents=True, exist_ok=True)
        self._write_source_tables(source)
        database = self.directory / "analysis.duckdb"
        with duckdb.connect(str(database), config={"storage_compatibility_version": STORAGE_VERSION}) as connection:
            connection.execute("SET preserve_insertion_order = false")
            connection.execute("SET temp_directory = ?", [str(self.directory / "duckdb-scratch")])
            for name in ("observations", "payloads"):
                connection.execute(
                    f"CREATE TABLE {name} AS SELECT * FROM read_parquet(?)", [str(self.directory / f"{name}.parquet")]
                )
            self._derive_tables(connection)
            for name in ("traces", "tools"):
                connection.execute(
                    f"COPY {name} TO ? (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE_BYTES '64MB')",
                    [str(self.directory / f"{name}.parquet")],
                )
            self._verify(connection)
        files: Record = {}
        for name in (*TABLES, "analysis"):
            path = database if name == "analysis" else self.directory / f"{name}.parquet"
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            files[name] = {"path": str(path), "sha256": digest, "bytes": path.stat().st_size}
            if name != "analysis":
                files[name]["records"] = parquet.ParquetFile(path).metadata.num_rows
            else:
                files[name]["storage_version"] = STORAGE_VERSION
        return files
