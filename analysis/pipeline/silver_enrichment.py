"""Publish a completed Silver snapshot with threads and turns to a separate bucket."""

from hashlib import file_digest
from pathlib import Path
from shutil import copytree, ignore_patterns

import duckdb

from .dbt_runner import DBT_PROJECTS, DUCKDB_MEMORY_LIMIT, build_dbt
from .records import Record, fingerprint
from .s3_store import S3Store
from .threads import THREAD_TABLES, add_threads
from .turns import TURN_TABLES, add_turns

SOURCE_SCHEMA_VERSION = 3
SCHEMA_VERSION = 2
MANIFEST = "silver/manifest.json"
_PHASE_3_INPUTS = ("int_traces", "int_sessions", *THREAD_TABLES, *TURN_TABLES)


def enriched_database_key(prefix: str) -> str:
    """Return the single publication key for a validated runs/RUN/SNAPSHOT prefix.

    :param prefix: Run and snapshot namespace shared with the source.
    :returns: Exact key of the published DuckDB file.
    """
    run_slug = prefix.split("/")[1]
    return f"{prefix}/silver/v{SCHEMA_VERSION}/{run_slug}.duckdb"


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

    def _build(self, database: Path) -> None:
        """Stage the stateful facts, validate with dbt, and close a standalone database.

        :param database: Verified, private copy of the phase 2 database.
        """
        with duckdb.connect(str(database), config={"memory_limit": DUCKDB_MEMORY_LIMIT, "threads": 4}) as db:
            add_threads(db)
            db.begin()
            add_turns(db)
            for table in _PHASE_3_INPUTS:
                db.execute(f"alter table {table} rename to phase_3_input_{table}")
            db.commit()
        project = self.scratch / "dbt"
        copytree(DBT_PROJECTS / "phase_3_silver_v2", project, ignore=ignore_patterns("target", "logs"))
        build_dbt(project, database)
        with duckdb.connect(str(database), config={"memory_limit": DUCKDB_MEMORY_LIMIT, "threads": 4}) as db:
            for table in _PHASE_3_INPUTS:
                db.execute(f"drop table phase_3_input_{table}")
            db.execute("checkpoint")

    def run(self) -> str:
        """Build and validate locally, then publish one database with source lineage in S3 metadata.

        :returns: S3 key of the successfully uploaded database.
        """
        original = self.source.get_json(MANIFEST)
        database = self._stage_database(original)
        self._build(database)
        key = enriched_database_key(self.destination.prefix)
        self.destination.client.upload_file(
            str(database),
            self.destination.bucket,
            key,
            ExtraArgs={
                "ServerSideEncryption": "AES256",
                "Metadata": {
                    "source-bucket": self.source.bucket,
                    "source-manifest-key": f"{self.source.prefix}/{MANIFEST}",
                    "source-manifest-sha256": fingerprint(original),
                    "source-database-key": original["database"]["key"],
                    "source-database-sha256": original["database"]["sha256"],
                },
            },
        )
        return key
