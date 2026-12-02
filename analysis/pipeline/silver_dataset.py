"""Deduplicate observation revisions with DuckDB while retaining exact payloads."""

import json
import logging
from pathlib import Path

from .dbt_runner import TABLES, DbtRunner
from .records import Record
from .s3_store import S3Store
from .verification import inspect_parquet

logger = logging.getLogger(__name__)
SCHEMA_VERSION = 3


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
        built = DbtRunner(self.scratch / "dbt", dict(zip(paths, bronze["parquet_keys"]))).build()
        report = {
            "status": "complete",
            "run_slug": bronze["run_slug"],
            "input_records": bronze["records"],
            "records": built["records"],
            "duplicates_removed": bronze["records"] - built["records"],
            "source_digest": built["source_digest"],
            "schema_version": SCHEMA_VERSION,
            "bronze_source_digest": bronze["source_digest"],
            "bronze_manifest": f"{self.store.prefix}/bronze/manifest.json",
            "parquet_key": f"{self.store.prefix}/silver/v{SCHEMA_VERSION}/int_observations.parquet",
            "dedupe_key": ["project_id", "observation_id"],
            "revision_order": ["updated_at DESC", "source_sha256 DESC", "source_row DESC"],
            "payloads_unchanged": True,
            "references_valid": True,
            "tables": {},
            "bronze_model": "stg_langfuse",
            "transform": "dbt-core/dbt-duckdb",
            "dbt": {"result_count": built["dbt_results"], "artifacts": {}},
        }
        for name, artifact in built["files"].items():
            key = f"{self.store.prefix}/silver/v{SCHEMA_VERSION}/{Path(artifact['path']).name}"
            self.store.client.upload_file(artifact["path"], self.store.bucket, key)
            entry = {key: value for key, value in artifact.items() if key != "path"}
            entry["key"] = key
            if name == "analysis":
                report["database"] = entry
            elif name in TABLES:
                report["tables"][name] = entry
            else:
                report["dbt"]["artifacts"][name] = entry
        self.store.put_json("silver/manifest.json", report)
        logger.info("Silver complete: %s", json.dumps(report))
        return report
