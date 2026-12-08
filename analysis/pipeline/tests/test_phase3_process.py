"""Exercise Phase 3 using synthetic journals and private local spool fixtures."""

import json
from pathlib import Path
from unittest.mock import Mock

import duckdb
import pytest
from analysis.pipeline.phases.phase3_process.consume import Consumer
from analysis.pipeline.phases.phase3_process.export import publish
from analysis.pipeline.phases.phase3_process.storage import LocalStorage, S3Storage
from analysis.pipeline.scanner import TABLES, Scanner
from analysis.pipeline.scanner_router import SOL, SONNET


def _journal(path: Path, model: str = SOL) -> Path:
    """Write an acknowledged manifest and its two open attempts to a fixture database."""
    with duckdb.connect(str(path)) as db:
        Scanner(db)
        db.execute(
            """
            insert into scan_snapshot values ('mine','sha');
            insert into scan_prompts values ('hash','base','question');
            insert into scan_chunks values ('w','mine',0,0,1,'[]','[]','sha'), ('x','mine',1,1,2,'[]','[]','sha');
            insert into int_scan_requests (work_id,run_id,chunk_key,state) values
                ('a','run','w','active'),('b','run','x','active');
            insert into int_scan_attempts (attempt_id,work_id,state,request_hash,batch_id,reserved_usd) values
                ('a','a','submitted','hash','receipt',10),('b','b','submitted','hash','receipt',10);
            insert into int_scan_batch_items values ('batch',0,'a','a','a'), ('batch',1,'b','b','b');
        """
        )
        db.execute("insert into int_scan_runs values ('run','mine',?,'rubric','hash','batch')", [model])
        db.execute(
            "insert into int_scan_batches (batch_key,model,remote_batch_id,wire_bytes,item_count,state) "
            "values ('batch',?,'receipt',100,2,'submitted')",
            [model],
        )
    return path


def _event(root: Path, event: str, receipt: str) -> None:
    """Write a normalized Phase 2 notification in the spool fixture."""
    directory = root / "events"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{event}.json").write_text(
        json.dumps({"id": event, "object": "event", "type": "batch.failed", "created_at": 1, "data": {"id": receipt}})
    )


def _receipt() -> dict:
    """Return an actual-shaped, partially populated terminal batch without successful items."""
    return {
        "id": "receipt",
        "model": SOL,
        "status": "failed",
        "request_counts": {"total": 2},
        "usage": {"cost": 3},
        "results": [{"custom_id": "a", "response": {"status_code": 500, "body": {"usage": {"cost": 1}}}}],
    }


@pytest.mark.parametrize("requested,reported", [(SOL, SOL), (SONNET, f"{SONNET}-20260928"), (SOL, f"{SOL}-20261117")])
def test_consume_dedupes_delivery_and_replays_cached_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, requested: str, reported: str
) -> None:
    """Persist before ingest, resume offline after interruption, and ignore duplicate hints."""
    journal = _journal(tmp_path / "journal.duckdb", requested)
    root = tmp_path / "spool"
    for event, receipt in [("first", "receipt"), ("repeat", "receipt"), ("other", "unowned")]:
        _event(root, event, receipt)
    storage = LocalStorage(root)
    poller = Mock(spec=["poll"])
    receipt_payload = _receipt() | {"model": reported}
    poller.poll.return_value = receipt_payload
    with duckdb.connect(str(journal)) as db:
        scanner = Scanner(db)
        with monkeypatch.context() as patch:
            patch.setattr(scanner, "_ingest_batch", Mock(side_effect=RuntimeError("interrupted")))
            with pytest.raises(RuntimeError, match="interrupted"):
                Consumer(scanner, "mine", storage, poller).run()
        poller.poll.assert_called_once_with("receipt")
        assert json.loads((root / "receipts/receipt.json").read_text()) == receipt_payload
    with duckdb.connect(str(journal)) as db:
        consumer = Consumer(Scanner(db), "mine", storage, None)
        assert consumer.run() == {
            "delivered": 1,
            "recovery": 0,
            "cached": 1,
            "pending": 0,
            "complete": 0,
            "partial": 1,
            "ingested": 2,
        }
        assert consumer.run()["ingested"] == 0
        assert db.execute("select count(*),sum(cost_usd) from scan_batch_usage").fetchone() == (1, 3)


@pytest.mark.parametrize(
    "override",
    [
        {"id": "different"},
        {"model": f"{SOL}-other"},
        {"model": f"{SOL}-20260230"},
        {"model": f"{SOL}-other-20261117"},
        {"model": "some-vendor/gpt-6.2-sol-20261117"},
        {"request_counts": {"total": 1}},
        {"status": "completed"},
        {"results": [{"custom_id": "foreign"}]},
        {"results": [{"custom_id": "a"}, {"custom_id": "a"}]},
    ],
)
def test_consume_does_not_cache_mismatches(tmp_path: Path, override: dict) -> None:
    """Validate ID, model, count and custom IDs before touching receipts or attempts."""
    journal = _journal(tmp_path / "journal.duckdb")
    root = tmp_path / "spool"
    poller = Mock(spec=["poll"])
    poller.poll.return_value = _receipt() | override
    with duckdb.connect(str(journal)) as db:
        consumer = Consumer(Scanner(db), "mine", LocalStorage(root), poller)
        assert consumer.run()["pending"] == 1
        poller.poll.assert_not_called()
        with pytest.raises(ValueError):
            consumer.run(recover_missed=True)
        poller.poll.assert_called_once_with("receipt")
        assert not (root / "receipts").exists()
        assert db.execute("select distinct state from int_scan_attempts").fetchall() == [("submitted",)]


def test_export_uses_integrity_gate_and_cost_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Gate all artifacts; on success publish 11 Parquets, the DuckDB and summary last."""
    journal = _journal(tmp_path / "journal.duckdb")
    storage = LocalStorage(tmp_path / "spool")
    poller = Mock(spec=["poll"])
    poller.poll.return_value = _receipt()
    with duckdb.connect(str(journal)) as db:
        assert Consumer(Scanner(db), "mine", storage, poller).run(recover_missed=True)["recovery"] == 1
    gate = Mock(side_effect=RuntimeError("integrity rejected"))
    monkeypatch.setattr("analysis.pipeline.phases.phase3_process.export.check_scanner", gate)
    output = tmp_path / "output"
    with pytest.raises(RuntimeError, match="integrity rejected"):
        publish(journal, "mine", LocalStorage(output))
    assert not output.exists()
    gate.side_effect = None
    result = publish(journal, "mine", LocalStorage(output))
    assert result["known_cost_usd"] == "3.00000000"
    assert {path.name for path in output.iterdir()} == {
        *(f"{table}.parquet" for table in TABLES),
        "enrichment.duckdb",
        "summary.json",
    }


def test_recovery_scopes_gets_to_the_selected_snapshot(tmp_path: Path) -> None:
    """Recovery ignores another snapshot and classifies a complete receipt."""
    journal = _journal(tmp_path / "journal.duckdb")
    storage = LocalStorage(tmp_path / "spool")
    poller = Mock(spec=["poll"])
    receipt = _receipt()
    receipt["status"] = "completed"
    receipt["results"].append({"custom_id": "b", "response": {"status_code": 500}})
    poller.poll.return_value = receipt
    with duckdb.connect(str(journal)) as db:
        scanner = Scanner(db)
        assert Consumer(scanner, "other", storage, poller).run(recover_missed=True)["ingested"] == 0
        poller.poll.assert_not_called()
        result = Consumer(scanner, "mine", storage, poller).run(recover_missed=True)
        assert (result["recovery"], result["complete"], result["partial"]) == (1, 1, 0)
        poller.poll.assert_called_once_with("receipt")


def test_s3_uses_conditional_private_put(tmp_path: Path) -> None:
    """Require create-only semantics, private encryption, and content checksum with fake S3."""
    client = Mock()
    source = tmp_path / "receipt.json"
    source.write_text("{}")
    assert S3Storage(client, "private", "scope").write("receipts/id.json", source)
    options = client.put_object.call_args.kwargs
    assert options["IfNoneMatch"] == "*"
    assert options["ServerSideEncryption"] == "AES256"
    assert options["Key"] == "scope/receipts/id.json"
    assert options["ChecksumSHA256"]
