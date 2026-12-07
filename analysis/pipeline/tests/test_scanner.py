"""Exercise scanner planning, replay, billing, and citation validation offline."""

import json
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
from analysis.pipeline.scanner import Scanner


class FakeRouter:
    """Return deterministic results without contacting any provider."""

    def __init__(self) -> None:
        self.calls = 0
        self.quote = ""
        self.source_id = ""
        self.batches: dict[str, list[dict]] = {}

    def complete(self, body: dict) -> dict:
        self.calls += 1
        row = {
            "title": "Orchard",
            "description": "Test",
            "category": "fixture",
            "tags": ["test"],
            "evidence": [{"source_id": self.source_id, "quote": self.quote}],
        }
        return {
            "id": f"response-{self.calls}",
            "usage": {"cost": 1},
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"findings": [row]})}}],
        }

    def submit(self, model: str, items: list[dict]) -> str:
        self.batches[model] = items
        return model

    def poll(self, batch_id: str) -> dict:
        results = []
        for item in reversed(self.batches[batch_id]):
            reply = self.complete(item["body"])
            results.append({"custom_id": item["custom_id"], "response": {"status_code": 200, "body": reply}})
        return {"status": "completed", "results": results}


def prepare_fixture(tmp_path: Path) -> tuple[Path, Path]:
    """Create minimal Silver tables and fixture prompts.

    :param tmp_path: Temporary fixture root.
    :returns: Database and prompt paths.
    """
    path = tmp_path / "silver.duckdb"
    with duckdb.connect(str(path)) as silver:
        silver.execute("""
            create table int_observations as select 'p' project_id, 'o' observation_id, 't' trace_id,
                null::varchar parent_observation_id, null::varchar session_id, 'test' environment,
                now() start_time, 'SPAN' type, 'fixture' name,
                'DEFAULT' level, 'i' input_payload_id, null::varchar output_payload_id;
            create table int_payloads as select 'i' payload_id, 'The orchard is open.' body;
        """)
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "base.md").write_text("Test fixture")
    for index in range(4):
        (prompts / f"question-{index}.md").write_text(f"Question {index}")
    return path, prompts


@pytest.mark.parametrize("quote, validation", [("The orchard is open.", "validated"), ("invented", "quarantined")])
def test_scan_replays_without_duplicate_attempts(tmp_path: Path, quote: str, validation: str) -> None:
    """Verify safe dispatch and out-of-order reconciliation across a restart.

    :param tmp_path: Temporary fixture root.
    :param quote: Verbatim or invented citation text.
    :param validation: Expected validation result.
    """
    source, prompts = prepare_fixture(tmp_path)
    enrichment = tmp_path / "enrichment.duckdb"
    router = FakeRouter()
    router.quote = quote
    with duckdb.connect(str(enrichment)) as db:
        scanner = Scanner(db)
        assert scanner.plan(source, "fixture", prompts) == 12
        assert scanner.plan(source, "fixture", prompts) == 12
        assert scanner.dispatch(router, "fixture", Decimal(9), 12) == 0
        source_map = db.execute("select source_map from scan_chunks").fetchall()
        assert len(source_map) == 1
        router.source_id = json.loads(source_map[0][0])[0]["source_id"]
        assert scanner.dispatch(router, "fixture", Decimal(120), 12) == 12
    with duckdb.connect(str(enrichment)) as db:
        scanner = Scanner(db)
        assert scanner.dispatch(router, "fixture", Decimal(120), 12) == 0
        assert scanner.reconcile(router, "fixture") == 8
        assert scanner.reconcile(router, "fixture") == 0
        assert router.calls == 12
        assert db.execute("select validation_state, count(*) from int_scan_findings group by 1").fetchall() == [
            (validation, 12),
        ]
        events = db.execute("select findings from gold_scan_events").fetchall()
        assert events == ([(3,)] * 4 if validation == "validated" else [])
        scanner.export(tmp_path / "output")
        assert len(list((tmp_path / "output").glob("*.parquet"))) == 8
