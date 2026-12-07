"""Build the shared, model-independent DuckDB window inventory for one Silver snapshot."""

import argparse
import hashlib
import json
from pathlib import Path

import duckdb

from .scanner_source import file_digest, prepare_source

SCHEMA = Path(__file__).with_name("window_inventory.sql")


def materialize_windows(db: duckdb.DuckDBPyConnection, silver: Path, snapshot: str) -> int:
    """Atomically save new windows, or reuse a previously rendered identical snapshot.

    :param db: Destination enrichment database with no active transaction.
    :param silver: Closed, immutable Silver DuckDB source.
    :param snapshot: Stable name for this input.
    :returns: Number of shared windows, not multiplied by models or questions.
    :raises ValueError: The source changed or the snapshot name is empty.
    """
    if not snapshot.strip():
        raise ValueError("Supply a nonempty snapshot ID")
    digest = file_digest(silver)
    db.execute("begin transaction")
    try:
        db.execute(SCHEMA.read_text())
        old = db.execute("select source_hash from scan_snapshot where snapshot_id=?", [snapshot]).fetchone()
        if old and old[0] != digest:
            raise ValueError("The snapshot ID already refers to a different Silver file")
        if old is None:
            db.execute("insert into scan_snapshot values (?, ?)", [snapshot, digest])
            for chunk in prepare_source(silver):
                bounds = (snapshot, chunk.ordinal, chunk.token_start, chunk.token_end)
                # Keep the same stable keys as existing enrichment journals.
                key = hashlib.sha256(json.dumps(bounds, separators=(",", ":")).encode()).hexdigest()
                db.execute(
                    "insert into scan_chunks values (?, ?, ?, ?, ?, ?, ?)",
                    [key, *bounds, chunk.text, json.dumps(chunk.spans, sort_keys=True, separators=(",", ":"))],
                )
            if file_digest(silver) != digest:
                raise ValueError("Silver changed during rendering")
        (count,) = db.execute("select count(*) from int_windows where snapshot_id=?", [snapshot]).fetchall()[0]
        db.execute("commit")
    except BaseException:
        db.execute("rollback")
        raise
    return int(count)


def main() -> None:
    """Read a pinned Silver file, write the private window inventory and print its row count."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--silver", required=True, type=Path)
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--db", required=True, type=Path)
    args = parser.parse_args()
    if args.db.resolve() == args.silver.resolve() or (args.db.exists() and args.db.samefile(args.silver)):
        parser.error("Use a separate destination database; Silver is immutable")
    with duckdb.connect(str(args.db)) as db:
        print(json.dumps({"windows": materialize_windows(db, args.silver, args.snapshot)}))


if __name__ == "__main__":
    main()
