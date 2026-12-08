"""Publish a completed Silver snapshot with threads and turns to a separate bucket."""

from hashlib import file_digest
from pathlib import Path

import duckdb
from pyarrow import parquet

from .dbt_runner import DUCKDB_MEMORY_LIMIT, TABLES, export_tables
from .records import Record, fingerprint
from .s3_store import S3Store
from .threads import THREAD_TABLES, add_threads
from .turns import TURN_TABLES, add_turns

SOURCE_SCHEMA_VERSION = 3
SCHEMA_VERSION = 2
MANIFEST = "silver/manifest.json"
_V3_ROLLUPS = {
    "int_traces": (
        "selected_start_time",
        "selected_end_time",
        "observation_count",
        "tool_call_count",
        "selected_root_count",
    ),
    "int_sessions": ("selected_start_time", "selected_end_time", "observation_count", "trace_count"),
}


def artifact(path: Path) -> Record:
    """Describe a staged artifact without exposing its local path.

    :param path: Closed, task-local file ready for uploading.
    :returns: The file size and SHA-256 checksum.
    """
    with path.open("rb") as stream:
        return {"sha256": file_digest(stream, "sha256").hexdigest(), "bytes": path.stat().st_size}


class SilverEnrichment:
    """Read one verified Silver database and publish a self-contained v2 snapshot."""

    def __init__(self, source: S3Store, destination: S3Store, scratch: Path) -> None:
        """Bind the read-only input and isolated publishing namespace.

        :param source: Current analysis artifact bucket and snapshot prefix.
        :param destination: V2 artifact bucket with the same snapshot prefix.
        :param scratch: Private task-local staging directory.
        :raises ValueError: Source and destination do not identify separate buckets for the same snapshot.
        """
        if source.bucket == destination.bucket or source.prefix != destination.prefix:
            raise ValueError("Enrich requires distinct buckets for the same snapshot")
        self.source, self.destination, self.scratch = source, destination, scratch

    def _stage_database(self, manifest: Record) -> Path:
        """Download the manifest's exact database and verify its bytes before opening it.

        :param manifest: Current Silver snapshot manifest.
        :returns: The path to the verified local copy.
        :raises ValueError: The manifest or downloaded database does not match the expected snapshot.
        """
        key = f"{self.source.prefix}/silver/v{SOURCE_SCHEMA_VERSION}/analysis.duckdb"
        database = manifest.get("database", {})
        if (
            manifest.get("status") != "complete"
            or manifest.get("schema_version") != SOURCE_SCHEMA_VERSION
            or manifest.get("run_slug") != self.source.prefix.split("/")[1]
            or database.get("key") != key
        ):
            raise ValueError("Enrich requires a completed v3 Silver snapshot in the source bucket")
        self.scratch.mkdir(parents=True, exist_ok=True)
        stage = self.scratch / "analysis.duckdb"
        self.source.client.download_file(self.source.bucket, key, str(stage))
        if artifact(stage) != {"bytes": database.get("bytes"), "sha256": database.get("sha256")}:
            raise ValueError("Source Silver database does not match its manifest")
        return stage

    def _upload(self, path: Path, source_digest: str) -> Record:
        """Upload a closed artifact at a content-addressed v2 key.

        :param path: Staged output file.
        :param source_digest: Verified SHA-256 of the original Silver database.
        :returns: Catalog entry with the file size, hash, and destination key.
        """
        entry = artifact(path)
        key = f"{self.destination.prefix}/silver/v{SCHEMA_VERSION}/{source_digest}/{entry['sha256']}/{path.name}"
        self.destination.client.upload_file(
            str(path), self.destination.bucket, key, ExtraArgs={"ServerSideEncryption": "AES256"}
        )
        return {**entry, "key": key}

    def run(self) -> Record:
        """Build all artifacts locally, then publish the completion manifest last.

        :returns: V2 manifest with a local artifact inventory and source lineage.
        """
        original = self.source.get_json(MANIFEST)
        database = self._stage_database(original)
        tables = TABLES + THREAD_TABLES + TURN_TABLES
        with duckdb.connect(
            str(database),
            config={"memory_limit": DUCKDB_MEMORY_LIMIT, "threads": 4, "storage_compatibility_version": "v1.1.0"},
        ) as db:
            for table, columns in _V3_ROLLUPS.items():
                db.execute(f"create or replace table {table} as select * exclude ({', '.join(columns)}) from {table}")
            add_threads(db)
            db.begin()
            add_turns(db)
            db.commit()
            export_tables(db, self.scratch, tables)
        source_digest = original["database"]["sha256"]
        report = {
            "status": "complete",
            "schema_version": SCHEMA_VERSION,
            "run_slug": original["run_slug"],
            "source_silver": {
                "bucket": self.source.bucket,
                "manifest_key": f"{self.source.prefix}/{MANIFEST}",
                "manifest_sha256": fingerprint(original),
                "schema_version": SOURCE_SCHEMA_VERSION,
                "database": original["database"],
            },
            "database": self._upload(database, source_digest),
            "tables": {},
        }
        for name in tables:
            path = self.scratch / f"{name}.parquet"
            report["tables"][name] = {
                **self._upload(path, source_digest),
                "records": parquet.ParquetFile(path).metadata.num_rows,
            }
        self.destination.put_json(MANIFEST, report)
        return report
