"""Verify migration and compatibility of the public scanner relations."""

from pathlib import Path

import duckdb
import pytest
from analysis.pipeline.scanner import Scanner


def test_legacy_request_table_migrates_once_and_stays_readable(tmp_path: Path) -> None:
    """Preserve legacy work keys and states on open and forbid writes through the old name.

    :param tmp_path: Directory for the isolated legacy scanner database.
    """
    journal = str(tmp_path / "legacy.duckdb")
    requests = [("work-a", "run-a", "chunk-a", "active", False), ("work-b", "run-b", "chunk-a", "complete", True)]
    with duckdb.connect(journal) as db:
        db.execute("""
            create table int_scan_windows (
                work_id varchar primary key, run_id varchar not null, chunk_key varchar not null,
                state varchar not null, saturated boolean not null default false, unique (run_id, chunk_key)
            );
            create view gold_scan_events as select work_id from int_scan_windows;
        """)
        db.executemany("insert into int_scan_windows values (?, ?, ?, ?, ?)", requests)

    for _ in range(2):
        with duckdb.connect(journal) as db:
            Scanner(db)
            assert db.execute("select * from int_scan_requests order by work_id").fetchall() == requests
            assert db.execute("select * from int_scan_windows order by work_id").fetchall() == requests
            assert db.execute("""
                select table_name, table_type from information_schema.tables
                where table_name in ('int_scan_requests', 'int_scan_windows') order by table_name
            """).fetchall() == [("int_scan_requests", "BASE TABLE"), ("int_scan_windows", "VIEW")]
            assert [column[0] for column in db.execute("describe int_scan_requests").fetchall()] == [
                "work_id",
                "run_id",
                "chunk_key",
                "state",
                "saturated",
            ]
            with pytest.raises(duckdb.ConstraintException):
                db.execute("insert into int_scan_requests values ('duplicate', 'run-a', 'chunk-a', 'queued', false)")
            with pytest.raises(duckdb.Error):
                db.execute("update int_scan_windows set state='queued' where work_id='work-a'")
