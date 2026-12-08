"""Run the standalone scanner data-quality checks without changing the journal."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

PROJECT = Path(__file__).with_name("scanner_dbt")


def check_scanner(database: Path) -> None:
    """Run all scanner dbt data tests against a closed, checkpointed DuckDB file.

    :param database: Local scanner journal to attach read-only.
    :raises ValueError: The path is not a checkpointed scanner database file.
    :raises RuntimeError: dbt did not run or reported a structural defect.
    """
    source = database.resolve()
    if not source.is_file() or Path(f"{source}.wal").exists():
        raise ValueError("Scanner checks require a closed local database with no pending WAL")
    executable = Path(sys.executable).with_name("dbt")
    with TemporaryDirectory(prefix="scanner-dbt-") as scratch:
        project = Path(scratch) / "project"
        shutil.copytree(PROJECT, project, ignore=shutil.ignore_patterns("target", "logs", "dbt_packages"))
        environment = {
            "PATH": os.defpath,
            "TMPDIR": scratch,
            "XDG_CONFIG_HOME": scratch,
            "SCANNER_CHECK_DATABASE": str(source),
            "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
            "DO_NOT_TRACK": "true",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        command = [
            str(executable),
            "test",
            "--project-dir",
            str(project),
            "--profiles-dir",
            str(project),
            "--no-partial-parse",
            "--no-use-colors",
            "--no-write-json",
        ]
        try:
            result = subprocess.run(
                command,
                cwd=scratch,
                env=environment,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except OSError:
            raise RuntimeError("Scanner dbt checks could not start") from None
        if result.returncode:
            raise RuntimeError("Scanner dbt integrity checks failed")
