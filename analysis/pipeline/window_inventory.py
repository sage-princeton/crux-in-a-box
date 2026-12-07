"""Build the shared, model-independent DuckDB window inventory for one Silver snapshot."""

import argparse
import hashlib
import json
from pathlib import Path

import duckdb

from .scanner_source import literal_gaps, prepare_source, restore_window, silver_stamp, verified_silver_digest

SCHEMA = Path(__file__).with_name("window_inventory.sql")


def initialize_windows(db: duckdb.DuckDBPyConnection) -> None:
    """Install canonical inventory metadata without replacing any legacy windows.

    :param db: Destination enrichment database.
    """
    db.execute(SCHEMA.read_text())


def _has_legacy_text(db: duckdb.DuckDBPyConnection) -> bool:
    """Check whether this inventory predates pointer-only window storage.

    :param db: Initialized inventory database.
    :returns: Whether scan_chunks has a non-null legacy text column.
    """
    return any(row[0] == "log_text" for row in db.execute("describe scan_chunks").fetchall())


def load_window(db: duckdb.DuckDBPyConnection, chunk_key: str) -> tuple[str, str]:
    """Return the original UTF-8 rendering and JSON source map for a window.

    :param db: Initialized inventory database.
    :param chunk_key: Stable identifier shared by runs over this window.
    :returns: Rendered log text and citation map in JSON form.
    :raises ValueError: The window, its pinned Silver file, or its bytes are invalid.
    """
    if _has_legacy_text(db):
        legacy = db.execute("select log_text, source_map from scan_chunks where chunk_key=?", [chunk_key]).fetchall()
        if not legacy:
            raise ValueError("Unknown scanner window")
        return legacy[0][0], legacy[0][1]
    row = db.execute(
        """
        select c.source_map, c.literal_gaps, c.rendered_sha256, p.source_path, s.source_hash
        from scan_chunks c join scan_silver_paths p using (snapshot_id)
        join scan_snapshot s using (snapshot_id) where c.chunk_key=?
        """,
        [chunk_key],
    ).fetchall()
    if not row:
        raise ValueError("Unknown scanner window or missing Silver pin")
    source_map, gaps, expected, source_path, source_digest = row[0]
    path = Path(source_path)
    stamp = silver_stamp(path)
    if verified_silver_digest(path, stamp) != source_digest:
        raise ValueError("The pinned Silver file no longer matches the inventory")
    rendered = restore_window(path, json.loads(source_map), json.loads(gaps))
    if silver_stamp(path) != stamp or hashlib.sha256(rendered).hexdigest() != expected:
        raise ValueError("Rendered window does not match the inventory checksum")
    return rendered.decode("utf-8"), source_map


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
    silver = silver.resolve(strict=True)
    stamp = silver_stamp(silver)
    digest = verified_silver_digest(silver, stamp)
    db.execute("begin transaction")
    try:
        initialize_windows(db)
        old = db.execute("select source_hash from scan_snapshot where snapshot_id=?", [snapshot]).fetchone()
        if old and old[0] != digest:
            raise ValueError("The snapshot ID already refers to a different Silver file")
        if old is None:
            db.execute("insert into scan_snapshot values (?, ?)", [snapshot, digest])
            legacy = _has_legacy_text(db)
            if not legacy:
                db.execute("insert into scan_silver_paths values (?, ?)", [snapshot, str(silver)])
            for chunk in prepare_source(silver):
                bounds = (snapshot, chunk.ordinal, chunk.token_start, chunk.token_end)
                # Keep the same stable keys as existing enrichment journals.
                key = hashlib.sha256(json.dumps(bounds, separators=(",", ":")).encode()).hexdigest()
                source_map = json.dumps(chunk.spans, sort_keys=True, separators=(",", ":"))
                if legacy:
                    db.execute(
                        "insert into scan_chunks values (?, ?, ?, ?, ?, ?, ?)", [key, *bounds, chunk.text, source_map]
                    )
                else:
                    gaps = json.dumps(literal_gaps(chunk), ensure_ascii=False, separators=(",", ":"))
                    checksum = hashlib.sha256(chunk.text.encode("utf-8")).hexdigest()
                    db.execute(
                        "insert into scan_chunks values (?, ?, ?, ?, ?, ?, ?, ?)",
                        [key, *bounds, source_map, gaps, checksum],
                    )
            if silver_stamp(silver) != stamp:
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
