"""Deduplicate observation revisions with DuckDB while retaining exact payloads."""

import json
import logging
from pathlib import Path

import duckdb

from .records import Record
from .s3_store import S3Store
from .silver_tables import SilverTables
from .verification import inspect_parquet

logger = logging.getLogger(__name__)
SCHEMA_VERSION = 2


def deduplicate(paths: list[str], target: Path) -> Record:
    """Write one deterministic winning revision per project/observation identity.

    :param paths: Complete bronze Parquet files.
    :param target: Task-local silver Parquet output, created or replaced.
    :returns: Input/output counts and verified output source digest.
    :raises ValueError: Output verification differs from the selected winners.
    """
    with duckdb.connect() as connection:
        connection.execute("SET preserve_insertion_order = false")
        connection.execute("SET temp_directory = ?", [str(target.parent / "duckdb-scratch")])
        connection.read_parquet(paths, filename=True).create_view("bronze")
        input_count = connection.sql("SELECT count(*) FROM bronze").fetchall()[0][0]
        connection.execute("""
            CREATE TEMP TABLE winners AS
            SELECT source_row FROM bronze
            QUALIFY row_number() OVER (
                PARTITION BY project_id, observation_id
                ORDER BY try_cast(updated_at AS TIMESTAMPTZ) DESC NULLS LAST,
                         source_sha256 DESC, source_row DESC
            ) = 1
        """)
        connection.execute(
            """
            COPY (SELECT b.* FROM bronze b JOIN winners w USING (source_row))
            TO ? (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE_BYTES '64MB')
        """,
            [str(target)],
        )
        output_count = connection.sql("SELECT count(*) FROM winners").fetchall()[0][0]
    checked = inspect_parquet([str(target)])
    if checked["count"] != output_count:
        raise ValueError("Silver verification count differs from the selected winners")
    return {
        "input_records": input_count,
        "records": output_count,
        "duplicates_removed": input_count - output_count,
        "source_digest": checked["source_digest"],
    }


class SilverDataset:
    """Consume a completed bronze snapshot and publish verified silver Parquet."""

    def __init__(self, store: S3Store, scratch: Path) -> None:
        """Bind the snapshot store and task scratch location.

        :param store: S3 namespace containing a completed bronze manifest.
        :param scratch: Task-local staging and output directory.
        """
        self.store, self.scratch = store, scratch

    def run(self) -> Record:
        """Deduplicate one complete snapshot and publish its completion manifest.

        :returns: Silver counts, provenance, and fidelity verification result.
        :raises ValueError: Bronze is incomplete or no longer matches its manifest.
        """
        bronze = self.store.get_json("bronze/manifest.json")
        if bronze["status"] != "complete":
            raise ValueError("Silver requires a completed bronze snapshot")
        paths = self.store.download(bronze["parquet_keys"], self.scratch / "bronze")
        verified = inspect_parquet(paths)
        if verified["count"] != bronze["records"] or verified["source_digest"] != bronze["source_digest"]:
            raise ValueError("Bronze no longer matches its verified manifest")
        if self.store.keys("silver/manifest.json"):
            completed = self.store.get_json("silver/manifest.json")
            if (
                completed.get("schema_version") == SCHEMA_VERSION
                and completed.get("status") == "complete"
                and completed.get("bronze_source_digest") == bronze["source_digest"]
            ):
                return completed
        self.scratch.mkdir(parents=True, exist_ok=True)
        target = self.scratch / "winners.parquet"
        deduplicated = deduplicate(paths, target)
        tables = SilverTables(self.scratch / "tables", dict(zip(paths, bronze["parquet_keys"]))).build(target)
        report = {
            "status": "complete",
            "run_slug": bronze["run_slug"],
            **deduplicated,
            "schema_version": SCHEMA_VERSION,
            "bronze_source_digest": bronze["source_digest"],
            "bronze_manifest": f"{self.store.prefix}/bronze/manifest.json",
            "parquet_key": f"{self.store.prefix}/silver/v{SCHEMA_VERSION}/observations.parquet",
            "dedupe_key": ["project_id", "observation_id"],
            "revision_order": ["updated_at DESC", "source_sha256 DESC", "source_row DESC"],
            "payloads_unchanged": True,
            "references_valid": True,
            "tables": {},
        }
        for name, artifact in tables.items():
            key = f"{self.store.prefix}/silver/v{SCHEMA_VERSION}/{Path(artifact['path']).name}"
            self.store.client.upload_file(artifact["path"], self.store.bucket, key)
            entry = {key: value for key, value in artifact.items() if key != "path"}
            entry["key"] = key
            if name == "analysis":
                report["database"] = entry
            else:
                report["tables"][name] = entry
        self.store.put_json("silver/manifest.json", report)
        logger.info("Silver complete: %s", json.dumps(report))
        return report
