"""Exercise scanner planning, replay, billing, and citation validation offline."""

import json
import sys
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
from analysis.pipeline import scan
from analysis.pipeline.scan_catalog_config import EVENT_SCHEMA, RUBRICS, RUNS, render_parts
from analysis.pipeline.scanner import Scanner
from analysis.pipeline.scanner_results import EVENT_FORMAT, LEGACY_FORMAT, SCHEMA


@pytest.fixture
def paper(tmp_path: Path) -> Path:
    """Write synthetic paper metadata for the leakage prompt.

    :param tmp_path: Temporary fixture root.
    :returns: The private paper fixture path.
    """
    path = tmp_path / "paper.toml"
    path.write_text(
        f'run = "{RUNS[0]}"\ntitle = "Synthetic title"\nauthors = ["Fixture Author"]\nabstract = "Fixture abstract"\n'
    )
    return path


class FakeRouter:
    """Return deterministic results without contacting any provider."""

    def __init__(self) -> None:
        self.calls = 0
        self.quote = ""
        self.source_id = ""
        self.batches: dict[str, list[dict]] = {}

    def complete(self, body: dict) -> dict:
        self.calls += 1
        result = body["response_format"]["json_schema"]
        citation = {"source_id": self.source_id, "quote": self.quote}
        legacy = {
            "title": "Orchard",
            "description": "Test",
            "category": "fixture",
            "tags": ["test"],
            "evidence": [citation],
        }
        if result["name"] == EVENT_FORMAT:
            assert result == {"name": EVENT_FORMAT, "schema": EVENT_SCHEMA, "strict": True}
            event = {"summary_of_event": "Orchard", "index_of_event": citation, "severity": 2, "confidence": 3}
            findings = [event, legacy, {**event, "severity": 4}]
        else:
            assert result == {"name": LEGACY_FORMAT, "schema": SCHEMA, "strict": True}
            findings = [legacy]
        return {
            "id": f"response-{self.calls}",
            "usage": {"cost": 1},
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"findings": findings})}}],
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
                now() start_time, 'SPAN' as type, 'fixture' as name,
                'DEFAULT' as level, 'i' input_payload_id, null::varchar output_payload_id;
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


def test_catalog_and_legacy_batches_resume_with_their_own_formats(tmp_path: Path, paper: Path) -> None:
    """Resume mixed work without guessing result format or altering citation evidence.

    :param tmp_path: Temporary location for synthetic Silver and scanner databases.
    :param paper: Synthetic original-paper metadata.
    """
    source, prompts = prepare_fixture(tmp_path)
    enrichment = tmp_path / "enrichment.duckdb"
    router = FakeRouter()
    router.quote = "The orchard is open."
    with duckdb.connect(str(enrichment)) as db:
        scanner = Scanner(db)
        assert scanner.plan(source, "fixture", prompts) == 12
        legacy_runs = db.execute("select * from int_scan_runs order by run_id").fetchall()
        db.execute("drop table scan_prompt_formats")
    with duckdb.connect(str(enrichment)) as db:
        scanner = Scanner(db)
        assert scanner.plan_catalog(source, "fixture", RUNS[0], rubric=RUBRICS[0], paper=paper) == 15
        assert scanner.plan_catalog(source, "fixture", RUNS[0], rubric=RUBRICS[0], paper=paper) == 15
        assert scanner.plan(source, "fixture", prompts) == 15
        assert (
            db.execute("select * from int_scan_runs where prompt_name like 'question-%' order by run_id").fetchall()
            == legacy_runs
        )
        router.source_id = json.loads(db.execute("select source_map from scan_chunks").fetchall()[0][0])[0]["source_id"]
        assert scanner.dispatch(router, "fixture", Decimal(150), 15) == 15

    with duckdb.connect(str(enrichment)) as db:
        scanner = Scanner(db)
        assert scanner.reconcile(router, "fixture") == 10
        assert scanner.reconcile(router, "fixture") == 0
        assert db.execute(
            "select validation_state, count(*) from int_scan_findings group by 1 order by 1"
        ).fetchall() == [
            ("quarantined", 6),
            ("validated", 15),
        ]
        assert db.execute("select count(*) from int_scan_tags").fetchall() == [(12,)]
        assert db.execute("select distinct byte_start, byte_end, quote from int_scan_evidence").fetchall() == [
            (0, len(router.quote.encode()), router.quote),
        ]
        assert db.execute(
            "select category, findings from gold_scan_events where prompt_name = ?", [f"{RUNS[0]}/{RUBRICS[0]}"]
        ).fetchall() == [(RUBRICS[0], 3)]


@pytest.mark.parametrize("rubric", [None, "leakage", "eval_awareness"])
def test_cli_catalog_plans_one_or_all_rubrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], paper: Path, rubric: str | None
) -> None:
    """Plan offline via CLI and store exactly the rendered prompt pairs.

    :param tmp_path: Temporary location for fixture inputs and outputs.
    :param monkeypatch: CLI argument replacement.
    :param capsys: Captured CLI JSON output.
    :param paper: Synthetic original-paper metadata.
    :param rubric: Single rubric selection, or all when omitted.
    """
    source, _ = prepare_fixture(tmp_path)
    enrichment = tmp_path / "enrichment.duckdb"
    args = [
        "scan",
        "--database",
        str(enrichment),
        "plan",
        "--silver",
        str(source),
        "--snapshot",
        "fixture",
        "--run",
        RUNS[0],
    ]
    if rubric is not None:
        args.extend(["--rubric", rubric])
    paper_path = paper if rubric in {None, "leakage"} else None
    if paper_path is not None:
        args.extend(["--paper", str(paper_path)])
    monkeypatch.setattr(sys, "argv", args)

    scan.main()

    names = RUBRICS if rubric is None else (rubric,)
    assert json.loads(capsys.readouterr().out) == {"work_items": 3 * len(names)}
    with duckdb.connect(str(enrichment), read_only=True) as db:
        actual = db.execute("""
            select distinct r.prompt_name, p.base, p.question
            from int_scan_runs r join scan_prompts p using (prompt_hash)
        """).fetchall()
        assert set(actual) == {(f"{RUNS[0]}/{name}", *render_parts(RUNS[0], name, paper_path)) for name in names}


@pytest.mark.parametrize(
    "options", [["--paper", "private.toml"], ["--rubric", RUBRICS[0]], ["--run", RUNS[0], "--prompts", "custom"]]
)
def test_cli_rejects_incompatible_catalog_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, options: list[str]
) -> None:
    """Reject incompatible options before opening or creating the journal.

    :param tmp_path: Temporary location for the prospective database.
    :param monkeypatch: CLI argument replacement.
    :param options: Incompatible prompt arguments.
    """
    enrichment = tmp_path / "enrichment.duckdb"
    monkeypatch.setattr(
        sys,
        "argv",
        ["scan", "--database", str(enrichment), "plan", "--silver", "unused.duckdb", "--snapshot", "fixture", *options],
    )

    with pytest.raises(SystemExit) as caught:
        scan.main()

    assert caught.value.code == 2
    assert not enrichment.exists()
