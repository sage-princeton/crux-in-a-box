"""Publish checked scanner journal artifacts and an aggregate completion marker."""

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from ...scanner import TABLES, encode, export_scanner
from ...scanner_checks import check_scanner
from .storage import Storage


def _summary(db: duckdb.DuckDBPyConnection, snapshot: str) -> dict:
    """Count the whole journal and report charges once per acknowledged receipt."""
    requests = dict(db.execute("select state,count(*) from int_scan_requests group by state order by state").fetchall())
    batches = dict(db.execute("select state,count(*) from int_scan_batches group by state order by state").fetchall())
    (cost, reserved, unknown) = db.execute("""
        with line_items as (
            select a.cost_usd, a.reserved_usd from int_scan_attempts a
            left join scan_batch_usage u on a.batch_id=u.batch_id where u.cost_usd is null
            union all
            select cost_usd, 0 from scan_batch_usage where cost_usd is not null
        )
        select coalesce(sum(cost_usd),0), coalesce(sum(reserved_usd) filter (where cost_usd is null),0),
            count(*) filter (where cost_usd is null) from line_items
        """).fetchall()[0]
    return {
        "snapshot": snapshot,
        "requests": requests,
        "batches": batches,
        "rows": {table: db.execute(f"select count(*) from {table}").fetchall()[0][0] for table in TABLES},
        "known_cost_usd": str(cost),
        "unknown_cost_reserved_usd": str(reserved),
        "unknown_cost_attempts": unknown,
    }


def publish(database: Path, snapshot: str, output: Storage) -> dict:
    """Gate export with dbt and write summary.json last, marking complete publication."""
    if not database.is_file() or Path(f"{database}.wal").exists():
        raise ValueError("Export requires a closed, checkpointed journal")
    if next(output.keys(""), None) is not None:
        raise ValueError("Scanner publication requires a new output destination")
    with TemporaryDirectory(prefix="scanner-publication-") as scratch:
        staged = Path(scratch) / "enrichment.duckdb"
        with duckdb.connect(str(database), read_only=True):
            shutil.copyfile(database, staged)
        check_scanner(staged)
        directory = Path(scratch) / "artifacts"
        with duckdb.connect(str(staged), read_only=True) as db:
            snapshots = db.execute("select snapshot_id from scan_snapshot").fetchall()
            if snapshots != [(snapshot,)]:
                raise ValueError("Export requires a journal containing only the selected snapshot")
            summary = _summary(db, snapshot)
            export_scanner(db, directory)
        marker = Path(scratch) / "summary.json"
        marker.write_text(encode(summary), encoding="utf-8")
        for path in (*sorted(directory.iterdir()), staged, marker):
            if not output.write(path.name, path):
                raise ValueError("Scanner publication requires a new output destination")
    return summary
