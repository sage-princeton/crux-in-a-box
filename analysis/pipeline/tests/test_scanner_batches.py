"""Verify native batch journaling and legacy migration with synthetic data only."""

from collections.abc import Iterator
from unittest.mock import Mock

import duckdb
import pytest
from analysis.pipeline.scanner_batches import BatchJournal
from analysis.pipeline.scanner_router import SOL, SONNET, OpenRouter, request_body


@pytest.fixture
def db() -> Iterator[duckdb.DuckDBPyConnection]:
    """Yield an in-memory journal with logical works and a minimal legacy attempt table."""
    with duckdb.connect(":memory:") as connection:
        connection.execute("""
            create table int_scan_runs (run_id varchar primary key, model varchar not null);
            create table int_scan_requests (work_id varchar primary key, run_id varchar not null);
            create table int_scan_attempts (attempt_id varchar primary key, work_id varchar not null,
                batch_id varchar, state varchar not null, created_at timestamptz default current_timestamp);
        """)
        connection.execute("insert into int_scan_runs values ('sonnet', ?), ('sol', ?)", [SONNET, SOL])
        connection.execute("insert into int_scan_requests values ('z', 'sonnet'), ('a', 'sonnet'), ('s', 'sol')")
        yield connection


def _batch(model: str, *keys: str) -> list[tuple[str, dict]]:
    """Build native item bodies including non-ASCII and escaped characters."""
    return [(key, request_body(model, 'Synthetic 🧪 "window"\n', "question", batch=True)) for key in keys]


def test_claim_captures_wire_bytes_and_original_order(db: duckdb.DuckDBPyConnection) -> None:
    """Match the router's actual encoded POST while leaving the body out of DuckDB."""
    journal = BatchJournal(db)
    journal.migrate()
    batch = _batch(SONNET, "z", "a")
    db.begin()
    batch_key = journal.claim(SONNET, batch)
    db.commit()

    session = Mock()
    session.request.return_value = Mock(status_code=202, **{"json.return_value": {"id": "receipt-z"}})
    receipt = OpenRouter("fake-key", session=session).submit(
        SONNET, [{"custom_id": key, "body": body} for key, body in batch]
    )
    wire = session.request.call_args.kwargs["data"]
    assert db.execute("select model, wire_bytes, item_count, state from int_scan_batches").fetchall() == [
        (SONNET, len(wire), 2, "dispatching")
    ]
    assert db.execute("select * from int_scan_batch_items order by ordinal").fetchall() == [
        (batch_key, 0, "z", "z", "z"),
        (batch_key, 1, "a", "a", "a"),
    ]
    db.begin()
    journal.acknowledge(batch_key, receipt)
    journal.verify_receipt(receipt, f"{SONNET}-20261207", 2, custom_ids=["a", "z"])
    journal.record_polled(receipt, "completed")
    db.commit()
    journal.migrate()
    assert db.execute("select batch_key, remote_batch_id, state from int_scan_batches").fetchall() == [
        (batch_key, receipt, "completed")
    ]


def test_journal_holds_uncertain_posts_and_preserves_split_lineage(db: duckdb.DuckDBPyConnection) -> None:
    """Retarget historical attempts without changing work IDs and link child POSTs to the split parent."""
    journal = BatchJournal(db)
    journal.migrate()
    db.begin()
    parent = journal.claim(SONNET, _batch(SONNET, "z", "a"))
    journal.reject(parent, "size_rejected", status_code=413)
    journal.retarget(parent, "z", "z:413:1")
    journal.retarget(parent, "a", "a:413:2")
    child = journal.claim(SONNET, _batch(SONNET, "z"), parent_key=parent)
    journal.unknown(child)
    db.commit()
    journal.migrate()

    assert set(db.execute("select batch_key, state, status_code, parent_key from int_scan_batches").fetchall()) == {
        (parent, "size_rejected", 413, None),
        (child, "unknown", None, parent),
    }
    assert set(db.execute("select batch_key, custom_id, attempt_id from int_scan_batch_items").fetchall()) == {
        (parent, "z", "z:413:1"),
        (parent, "a", "a:413:2"),
        (child, "z", "z"),
    }


@pytest.mark.parametrize("keys", [("z", "s"), ("missing",), ("z", "z")])
def test_claim_rejects_invalid_membership(db: duckdb.DuckDBPyConnection, keys: tuple[str, ...]) -> None:
    """Refuse mixed models, unknown work, and duplicate identifiers before claim."""
    journal = BatchJournal(db)
    journal.migrate()
    with pytest.raises(ValueError):
        journal.claim(SONNET, _batch(SONNET, *keys))
    assert db.execute("select count(*) from int_scan_batches").fetchone() == (0,)


def test_receipts_are_unique_and_results_must_match(db: duckdb.DuckDBPyConnection) -> None:
    """Reject a reused receipt and wrong model, count, or result membership."""
    journal = BatchJournal(db)
    journal.migrate()
    first = journal.claim(SONNET, _batch(SONNET, "a", "z"))
    second = journal.claim(SOL, _batch(SOL, "s"))
    journal.acknowledge(first, "receipt")

    with pytest.raises(duckdb.ConstraintException):
        journal.acknowledge(second, "receipt")
    for model, count, ids in (
        (SOL, 2, None),
        (f"{SONNET}-latest", 2, None),
        (f"{SONNET}-2026-02-30", 2, None),
        (f"{SONNET}-20260928-preview", 2, None),
        (SONNET, 1, None),
        (SONNET, 2, ["z", "z"]),
        (SONNET, 2, ["a", "s"]),
    ):
        with pytest.raises(ValueError, match="does not match"):
            journal.verify_receipt("receipt", model, count, custom_ids=ids)


def test_pinned_model_version_must_match_exactly(db: duckdb.DuckDBPyConnection) -> None:
    """A request for a specific dated model may not be fulfilled by another release or alias."""
    pinned = f"{SONNET}-20260928"
    journal = BatchJournal(db)
    journal.migrate()
    db.execute(
        "insert into int_scan_batches (batch_key,model,remote_batch_id,item_count,state) values ('b',?,'r',1,'submitted')",
        [pinned],
    )
    journal.verify_receipt("r", pinned, 1)
    for other in (SONNET, f"{SONNET}-20260929", f"{pinned}-20261208"):
        with pytest.raises(ValueError, match="does not match"):
            journal.verify_receipt("r", other, 1)


def test_migrate_backfills_only_known_receipts_without_guessing_order(db: duckdb.DuckDBPyConnection) -> None:
    """Reopen legacy receipts with stable keys, assuming no order or wire size."""
    db.execute("""
        insert into int_scan_attempts (attempt_id, work_id, batch_id, state) values
            ('a', 'a', 'known', 'submitted'), ('z', 'z', 'known', 'complete'),
            ('s', 's', null, 'dispatching');
    """)
    journal = BatchJournal(db)
    journal.migrate()
    before = db.execute("select batch_key, model, remote_batch_id, wire_bytes, item_count, state from int_scan_batches")
    ((batch_key, model, receipt, size, count, state),) = before.fetchall()
    assert (model, receipt, size, count, state) == (SONNET, "known", None, 2, "submitted")

    BatchJournal(db).migrate()

    assert db.execute("select batch_key from int_scan_batches").fetchall() == [(batch_key,)]
    assert db.execute("select * from int_scan_batch_items order by custom_id").fetchall() == [
        (batch_key, None, "a", "a", "a"),
        (batch_key, None, "z", "z", "z"),
    ]
    assert db.execute("select state from int_scan_attempts where attempt_id='s'").fetchone() == ("dispatching",)


def test_migrate_rejects_mixed_model_history_without_partial_backfill(db: duckdb.DuckDBPyConnection) -> None:
    """Roll back migration if one historical receipt points to incompatible models."""
    db.execute("""
        insert into int_scan_attempts (attempt_id, work_id, batch_id, state) values
            ('legacy-a', 'a', 'valid', 'submitted'), ('legacy-z', 'z', 'bad', 'submitted'),
            ('legacy-s', 's', 'bad', 'submitted');
    """)
    journal = BatchJournal(db)

    with pytest.raises(duckdb.InvalidInputException, match="does not identify a single model"):
        journal.migrate()

    assert db.execute("select count(*) from int_scan_attempts").fetchone() == (3,)
    assert db.execute(
        "select count(*) from information_schema.tables where table_name='int_scan_batches'"
    ).fetchone() == (0,)
    db.execute("update int_scan_attempts set batch_id='other' where attempt_id='legacy-s'")
    journal.migrate()
    assert db.execute("select count(*) from int_scan_batch_items").fetchone() == (3,)
