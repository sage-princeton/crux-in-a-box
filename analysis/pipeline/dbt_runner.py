"""Execute dbt's silver DAG and package verified final models for publication."""

import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import duckdb
from pyarrow import parquet

from .records import Record, multiset_digest

DUCKDB_MEMORY_LIMIT = "8GB"
DBT_PROJECTS = Path(__file__).with_name("dbt")

TABLES = tuple(
    "int_" + name
    for name in ("observations", "traces", "sessions", "models", "tools", "payloads", "tags", "tag_assignments")
)


def export_tables(connection: duckdb.DuckDBPyConnection, output: Path, tables: tuple[str, ...] = TABLES) -> None:
    """Write final models as bounded Parquet row groups without changing values.

    :param connection: Built and tested dbt database connection.
    :param output: Existing task-local output directory.
    :param tables: Trusted SQL identifiers of the physical tables to export.
    """
    connection.execute("SET preserve_insertion_order = false")
    for name in tables:
        connection.execute(
            f"COPY {name} TO ? (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE_BYTES '64MB')",
            [str(output / f"{name}.parquet")],
        )


def build_dbt(project: Path, database: Path, variables: dict[str, str] | None = None) -> None:
    """Run and test a local dbt project before publishing any artifacts.

    :param project: Task-local project containing models and the DuckDB profile.
    :param database: Task-local database the project builds into.
    :param variables: Additional project-specific environment values.
    :raises RuntimeError: Any dbt model or data test fails.
    """
    environment = dict(os.environ)
    environment.update(
        CRUX_DBT_DATABASE=str(database.resolve()),
        CRUX_DUCKDB_MEMORY_LIMIT=DUCKDB_MEMORY_LIMIT,
        DBT_SEND_ANONYMOUS_USAGE_STATS="false",
        DO_NOT_TRACK="true",
    )
    environment.update(variables or {})
    environment["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(Path(__file__).resolve().parents[2]), environment.get("PYTHONPATH")])
    )
    command = [
        str(Path(sys.executable).with_name("dbt")),
        "build",
        "--project-dir",
        str(project),
        "--profiles-dir",
        str(project),
        "--no-partial-parse",
        "--no-use-colors",
    ]
    log = project.parent / "dbt-output.log"
    with log.open("w") as stream:
        result = subprocess.run(command, env=environment, stdout=stream, stderr=subprocess.STDOUT, check=False)
    if result.returncode:
        detail = log.read_text()[-4000:]
        raise RuntimeError(f"dbt build failed: {detail}")


class DbtRunner:
    """Own one isolated dbt build and its portable output artifacts."""

    def __init__(self, directory: Path, bronze_keys: dict[str, str]) -> None:
        """Bind task-local work and the completed bronze file inventory.

        :param directory: Private build, spill, log, and output directory.
        :param bronze_keys: Downloaded paths mapped to their exact S3 keys.
        """
        self.directory = directory.resolve()
        self.bronze_keys = {str(Path(path).resolve()): key for path, key in bronze_keys.items()}
        self.project = self.directory / "project"
        self.database = self.directory / "work.duckdb"

    def _prepare(self) -> dict[str, str]:
        """Copy phase 2 dbt models and write their local source inventory.

        :returns: Additional dbt environment values for the Bronze file list.
        """
        source = DBT_PROJECTS
        shutil.copytree(
            source, self.project, ignore=shutil.ignore_patterns("phase_3_silver_v2", "target", "logs", "__pycache__")
        )
        seeds = self.project / "seeds"
        seeds.mkdir(exist_ok=True)
        with (seeds / "bronze_inventory.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["local_path", "bronze_object_key"])
            writer.writerows(self.bronze_keys.items())
        files = "[" + ",".join("'" + path.replace("'", "''") + "'" for path in self.bronze_keys) + "]"
        return {"CRUX_BRONZE_FILES_SQL": files}

    def _export(self) -> Record:
        """Export the final dbt tables and a standalone compatible database.

        :returns: Verified model counts and local artifact inventory.
        """
        output = self.directory / "output"
        output.mkdir()
        with duckdb.connect(
            str(self.database), read_only=True, config={"memory_limit": DUCKDB_MEMORY_LIMIT}
        ) as connection:
            connection.execute("SET preserve_insertion_order = false")
            source_hashes = Counter(
                row[0] for row in connection.sql("SELECT source_sha256 FROM int_observation_revisions").fetchall()
            )
            export_tables(connection, output)
        database = output / "analysis.duckdb"
        with duckdb.connect(str(database), config={"storage_compatibility_version": "v1.1.0"}) as connection:
            connection.execute("SET memory_limit = ?", [DUCKDB_MEMORY_LIMIT])
            connection.execute("SET threads = 2")
            connection.execute("SET preserve_insertion_order = false")
            escaped = str(self.database).replace("'", "''")
            connection.execute(f"ATTACH '{escaped}' AS build (READ_ONLY)")
            connection.execute("CREATE TABLE stg_langfuse AS SELECT * FROM build.main.stg_langfuse")
            for name in TABLES:
                connection.execute(
                    f"CREATE TABLE {name} AS SELECT * FROM read_parquet(?)", [str(output / f"{name}.parquet")]
                )
        artifacts: Record = {}
        paths = [(name, output / f"{name}.parquet") for name in TABLES] + [("analysis", database)]
        for name in ("manifest", "run_results"):
            target = output / f"dbt_{name}.json"
            shutil.copyfile(self.project / "target" / f"{name}.json", target)
            paths.append(("dbt_" + name, target))
        for name, path in paths:
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            artifacts[name] = {"path": str(path), "sha256": digest, "bytes": path.stat().st_size}
            if name in TABLES:
                artifacts[name]["records"] = parquet.ParquetFile(path).metadata.num_rows
        results = json.loads((output / "dbt_run_results.json").read_text())
        return {
            "files": artifacts,
            "records": artifacts["int_observations"]["records"],
            "source_digest": multiset_digest(source_hashes),
            "dbt_results": len(results["results"]),
        }

    def build(self) -> Record:
        """Run dbt models/tests and return publication-ready artifacts.

        :returns: Final table inventory, source checksum, and build result count.
        """
        self.directory.mkdir(parents=True, exist_ok=True)
        build_dbt(self.project, self.database, self._prepare())
        return self._export()
