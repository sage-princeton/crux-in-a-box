"""Exercise scanner planning, replay, billing, and citation validation offline."""

import json
import sys
from pathlib import Path

import duckdb
import pytest
from analysis.pipeline import scan, window_inventory
from analysis.pipeline.scan_catalog_config import EVENT_SCHEMA, RUBRICS, RUNS, render_parts
from analysis.pipeline.scanner import Scanner, identity
from analysis.pipeline.scanner_results import EVENT_FORMAT, LEGACY_FORMAT, SCHEMA
from analysis.pipeline.scanner_router import ROUTES, SOL, SONNET, RouterError
from analysis.pipeline.scanner_source import Chunk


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
        self.quote = ""
        self.source_id = ""
        self.batches: dict[str, tuple[str, list[dict]]] = {}
        self.polled: list[str] = []

    def complete(self, body: dict) -> dict:
        """Fail if the scanner tries to use the synchronous API."""
        pytest.fail("Native batch scanner called the synchronous endpoint")

    def _reply(self, item: dict) -> dict:
        """Return a fake response whose ID independently attests the item association."""
        result = item["body"]["response_format"]["json_schema"]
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
            "id": f"response-{item['custom_id']}",
            "usage": {"cost": 1},
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"findings": findings})}}],
        }

    def submit(self, model: str, items: list[dict]) -> str:
        """Capture successive POSTs without overwriting earlier batches."""
        batch_id = f"batch-{len(self.batches) + 1}"
        self.batches[batch_id] = (model, items)
        return batch_id

    def poll(self, batch_id: str) -> dict:
        """Attest the submitted model, count, and item IDs in reverse order."""
        self.polled.append(batch_id)
        model, items = self.batches[batch_id]
        results = []
        for item in reversed(items):
            reply = self._reply(item)
            results.append({"custom_id": item["custom_id"], "response": {"status_code": 200, "body": reply}})
        return {
            "id": batch_id,
            "model": model + "-2026-12-07" if model == SONNET else model,
            "request_counts": {"total": len(items)},
            "status": "completed",
            "results": results,
        }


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
        assert scanner.plan(source, "fixture", prompts) == 8
        assert scanner.plan(source, "fixture", prompts) == 8
        assert "log_text" not in {row[0] for row in db.execute("describe int_windows").fetchall()}
        assert db.execute("select count(*) from int_windows").fetchone() == (1,)
        with pytest.raises(ValueError, match="positive request limit"):
            scanner.dispatch(router, "fixture", 0)
        source_map = db.execute("select source_map from int_windows").fetchall()
        assert len(source_map) == 1
        router.source_id = json.loads(source_map[0][0])[0]["source_id"]
        assert scanner.dispatch(router, "fixture", 8) == 8
        assert db.execute("select sum(reserved_usd) from int_scan_attempts").fetchall() == [(0,)]
    with duckdb.connect(str(enrichment)) as db:
        scanner = Scanner(db)
        assert scanner.dispatch(router, "fixture", 8) == 0
        assert scanner.reconcile(router, "fixture") == 8
        assert scanner.reconcile(router, "fixture") == 0
        assert set(router.polled) == set(router.batches)
        assert db.execute("select validation_state, count(*) from int_scan_findings group by 1").fetchall() == [
            (validation, 8),
        ]
        events = db.execute("select findings from gold_scan_events").fetchall()
        assert events == ([(2,)] * 4 if validation == "validated" else [])
        scanner.export(tmp_path / "output")
        assert {path.stem for path in (tmp_path / "output").glob("*.parquet")} == {
            "int_windows",
            "int_scan_runs",
            "int_scan_requests",
            "int_scan_attempts",
            "int_scan_findings",
            "int_scan_evidence",
            "int_scan_tags",
            "int_scan_batches",
            "int_scan_batch_items",
            "scan_batch_usage",
            "gold_scan_events",
        }
        assert "log_text" not in {
            row[0]
            for row in db.execute(
                "describe select * from read_parquet(?)", [str(tmp_path / "output/int_windows.parquet")]
            ).fetchall()
        }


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
        assert scanner.plan(source, "fixture", prompts) == 8
        legacy_runs = db.execute("select * from int_scan_runs order by run_id").fetchall()
        db.execute("drop table scan_prompt_formats")
    with duckdb.connect(str(enrichment)) as db:
        scanner = Scanner(db)
        assert scanner.plan_catalog(source, "fixture", RUNS[0], rubric=RUBRICS[0], paper=paper) == 10
        assert scanner.plan_catalog(source, "fixture", RUNS[0], rubric=RUBRICS[0], paper=paper) == 10
        assert scanner.plan(source, "fixture", prompts) == 10
        assert (
            db.execute("select * from int_scan_runs where prompt_name like 'question-%' order by run_id").fetchall()
            == legacy_runs
        )
        router.source_id = json.loads(db.execute("select source_map from int_windows").fetchall()[0][0])[0]["source_id"]
        assert scanner.dispatch(router, "fixture", 10) == 10

    with duckdb.connect(str(enrichment)) as db:
        scanner = Scanner(db)
        assert scanner.reconcile(router, "fixture") == 10
        assert scanner.reconcile(router, "fixture") == 0
        assert db.execute(
            "select validation_state, count(*) from int_scan_findings group by 1 order by 1"
        ).fetchall() == [
            ("quarantined", 4),
            ("validated", 10),
        ]
        assert db.execute("select count(*) from int_scan_tags").fetchall() == [(8,)]
        assert db.execute("select distinct byte_start, byte_end, quote from int_scan_evidence").fetchall() == [
            (0, len(router.quote.encode()), router.quote),
        ]
        assert db.execute(
            "select category, findings from gold_scan_events where prompt_name = ?", [f"{RUNS[0]}/{RUBRICS[0]}"]
        ).fetchall() == [(RUBRICS[0], 2)]


@pytest.mark.parametrize("window_count", [8, 9])
def test_catalog_packs_ordered_batches_per_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, paper: Path, window_count: int
) -> None:
    """Pack each small-byte model queue into one job, even above 40 items.

    :param tmp_path: Temporary location for the synthetic Silver input.
    :param monkeypatch: Fixture used to inject the requested window count.
    :param paper: Synthetic paper metadata for the leakage rubric.
    :param window_count: Number of fixture windows to plan.
    """
    source, _ = prepare_fixture(tmp_path)
    monkeypatch.setattr(
        window_inventory,
        "prepare_source",
        lambda _: iter(
            Chunk(index, index * 225_000, index * 225_000 + 250_000, f"synthetic window {index}", [])
            for index in range(window_count)
        ),
    )
    router = FakeRouter()
    with duckdb.connect(":memory:") as db:
        scanner = Scanner(db)
        assert set(ROUTES) == {SONNET, SOL}
        per_model = window_count * len(RUBRICS)
        assert scanner.plan_catalog(source, "fixture", RUNS[0], paper=paper) == 2 * per_model
        assert db.execute("select distinct transport from int_scan_runs").fetchall() == [("batch",)]
        assert scanner.dispatch(router, "fixture", limit=None) == 2 * per_model

        work = {
            work_id: (model, ordinal, prompt)
            for work_id, model, ordinal, prompt in db.execute("""
            select work_id, model, ordinal, prompt_name from int_scan_requests
            join int_scan_runs using (run_id) join int_windows on window_id=chunk_key
        """).fetchall()
        }
        submitted = []
        for model in ROUTES:
            parts = [items for route, items in router.batches.values() if route == model]
            (items,) = parts
            assert len(items) == per_model
            keys = [item["custom_id"] for item in items]
            submitted.extend(keys)
            assert [work[key][1] for key in keys] == [index for index in range(window_count) for _ in RUBRICS]
            assert {work[key] for key in keys} == {
                (model, index, f"{RUNS[0]}/{rubric}") for index in range(window_count) for rubric in RUBRICS
            }
            for start in range(0, len(items), len(RUBRICS)):
                prefixes = [item["body"]["messages"][0]["content"] for item in items[start : start + len(RUBRICS)]]
                assert all(prefix == prefixes[0] for prefix in prefixes)

        assert len(set(submitted)) == len(submitted) == len(work)
        receipts = db.execute("""
            select batch_key, model, remote_batch_id, item_count, state, parent_key
            from int_scan_batches
        """).fetchall()
        assert len(receipts) == len(ROUTES)
        for batch_key, model, remote_batch_id, item_count, state, parent_key in receipts:
            captured_model, items = router.batches[remote_batch_id]
            assert (model, item_count, state, parent_key) == (captured_model, len(items), "submitted", None)
            members = db.execute(
                """
                select i.custom_id, r.work_id, a.attempt_id
                from int_scan_batch_items i join int_scan_requests r on r.work_id=i.work_id
                join int_scan_attempts a on a.attempt_id=i.attempt_id and a.work_id=r.work_id
                where i.batch_key=? order by i.ordinal
            """,
                [batch_key],
            ).fetchall()
            assert members == [(item["custom_id"],) * 3 for item in items]
        assert scanner.reconcile(router, "fixture") == 2 * per_model
        assert db.execute("select distinct state from int_scan_batches").fetchall() == [("completed",)]
        assert scanner.dispatch(router, "fixture", limit=None) == 0
        assert scanner.reconcile(router, "fixture") == 0
        assert db.execute("select count(*) from int_scan_batch_items").fetchone() == (len(submitted),)
        assert sorted(router.polled) == sorted(router.batches)
        assert set(db.execute("select attempt_id, response_id from int_scan_attempts").fetchall()) == {
            (key, f"response-{key}") for key in submitted
        }


def test_reopens_unsettled_manifest_after_last_item_commits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Replay the terminal receipt when all items are durable but its manifest is not settled.

    :param tmp_path: Directory for local Silver input and a persistent scanner journal.
    :param monkeypatch: Fixture used to interrupt reconciliation after its last item commit.
    """
    source, prompts = prepare_fixture(tmp_path)
    journal = str(tmp_path / "replay.duckdb")
    router = FakeRouter()
    router.quote = "The orchard is open."
    with duckdb.connect(journal) as db:
        scanner = Scanner(db)
        assert scanner.plan(source, "fixture", prompts) == 8
        db.execute(
            "delete from int_scan_requests where run_id in (select run_id from int_scan_runs where model=?)",
            [SOL],
        )
        assert scanner.dispatch(router, "fixture", 4) == 4
        (batch_id,) = router.batches
        assert router.batches[batch_id][0] == SONNET
        router.source_id = json.loads(db.execute("select source_map from int_windows").fetchall()[0][0])[0]["source_id"]
        finish = scanner.finish

        def interrupted_finish(work_id: str, body: dict, error: str | None = None) -> int:
            """Interrupt immediately after the final successful item commit.

            :param work_id: Canonical attempt identity.
            :param body: Completion envelope from the fake router.
            :param error: Optional failure recorded with the attempt.
            :returns: Number of attempts processed before the interruption.
            :raises RuntimeError: Simulated interruption after the final commit.
            """
            changed = finish(work_id, body, error)
            if db.execute("select count(*) from int_scan_attempts where state='submitted'").fetchone() == (0,):
                raise RuntimeError("fixture interruption after item commit")
            return changed

        with monkeypatch.context() as patch:
            patch.setattr(scanner, "finish", interrupted_finish)
            with pytest.raises(RuntimeError, match="fixture interruption"):
                scanner.reconcile(router, "fixture")
        assert db.execute("select count(*) from int_scan_findings").fetchone() == (4,)
        assert db.execute("select count(*) from scan_batch_usage").fetchone() == (0,)
        assert db.execute("select state from int_scan_batches").fetchone() == ("submitted",)

    with duckdb.connect(journal) as db:
        scanner = Scanner(db)
        assert scanner.reconcile(router, "fixture") == 0
        assert scanner.reconcile(router, "fixture") == 0
        assert router.polled == [batch_id, batch_id]
        assert db.execute("select count(*) from int_scan_findings").fetchone() == (4,)
        assert db.execute("select batch_id from scan_batch_usage").fetchall() == [(batch_id,)]
        assert db.execute("select state from int_scan_batches").fetchone() == ("completed",)


@pytest.mark.parametrize("mismatch", ["id", "model", "count", "foreign", "duplicate", "missing"])
def test_poll_rejects_mismatched_batch_before_saving_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mismatch: str
) -> None:
    """Reject untrusted receipts and result membership before recording any findings."""
    source, prompts = prepare_fixture(tmp_path)
    router = FakeRouter()
    with duckdb.connect(":memory:") as db:
        scanner = Scanner(db)
        scanner.plan(source, "fixture", prompts)
        assert scanner.dispatch(router, "fixture", 4) == 4
        batch_id = next(iter(router.batches))
        bad = router.poll(batch_id)
        if mismatch == "id":
            bad["id"] = "wrong-batch"
        elif mismatch == "model":
            bad["model"] = "wrong-model"
        elif mismatch == "count":
            bad["request_counts"]["total"] += 1
        elif mismatch == "foreign":
            bad["results"][0]["custom_id"] = "foreign-work"
        elif mismatch == "duplicate":
            bad["results"][0]["custom_id"] = bad["results"][1]["custom_id"]
        else:
            bad["results"].pop()
        monkeypatch.setattr(router, "poll", lambda _: bad)

        with pytest.raises((ValueError, RouterError)):
            scanner.reconcile(router, "fixture")

        assert db.execute("select distinct state from int_scan_attempts").fetchall() == [("submitted",)]
        assert db.execute("select count(*) from int_scan_findings").fetchone() == (0,)
        assert db.execute("select count(*) from scan_batch_usage").fetchone() == (0,)


@pytest.mark.parametrize("status", [404, 429])
def test_poll_skips_only_the_temporarily_unavailable_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    """Finish other batches even when one remote receipt cannot be polled yet."""
    source, prompts = prepare_fixture(tmp_path)
    router = FakeRouter()
    with duckdb.connect(":memory:") as db:
        scanner = Scanner(db)
        scanner.plan(source, "fixture", prompts)
        assert scanner.dispatch(router, "fixture", 8) == 8
        delayed = next(iter(router.batches))
        poll = router.poll

        def poll_available(batch_id: str) -> dict:
            """Return a fake batch except for the selected unavailable receipt."""
            if batch_id == delayed:
                raise RouterError("Fixture receipt unavailable", status_code=status)
            return poll(batch_id)

        with monkeypatch.context() as patch:
            patch.setattr(router, "poll", poll_available)
            assert scanner.reconcile(router, "fixture") == 4
            assert db.execute("select distinct batch_id from int_scan_attempts where state='submitted'").fetchall() == [
                (delayed,)
            ]
        assert scanner.reconcile(router, "fixture") == 4
        assert scanner.reconcile(router, "fixture") == 0


@pytest.mark.parametrize("oversize_item", [False, True])
def test_definitive_413_splits_in_order_without_replaying_accepted_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, oversize_item: bool
) -> None:
    """Split rejected batches in order and keep an oversized singleton out of the queue.

    :param tmp_path: Temporary location for the synthetic Silver input.
    :param monkeypatch: Fixture used to replace the router's submit method.
    :param oversize_item: Whether one item still fails after splitting to a singleton.
    """
    source, prompts = prepare_fixture(tmp_path)
    router = FakeRouter()
    posts: list[list[str]] = []
    submit = router.submit

    def reject_oversize(model: str, items: list[dict]) -> str:
        """Accept singletons except for the selected permanently oversized item."""
        keys = [item["custom_id"] for item in items]
        posts.append(keys)
        if len(keys) > 1 or (oversize_item and keys[0] == posts[0][-1]):
            raise RouterError("Fixture payload too large", status_code=413, possibly_submitted=False)
        return submit(model, items)

    monkeypatch.setattr(router, "submit", reject_oversize)
    with duckdb.connect(":memory:") as db:
        scanner = Scanner(db)
        assert scanner.plan(source, "fixture", prompts) == 8
        if oversize_item:
            with pytest.raises(RouterError, match="Fixture payload too large"):
                scanner.dispatch(router, "fixture", 7)
        else:
            assert scanner.dispatch(router, "fixture", 7) == 7
        first, second, third, last = posts[0]
        assert posts[:7] == [
            [first, second, third, last],
            [first, second],
            [first],
            [second],
            [third, last],
            [third],
            [last],
        ]
        accepted = [item["custom_id"] for _, items in router.batches.values() for item in items]
        assert accepted[: 3 if oversize_item else 4] == ([first, second, third] if oversize_item else posts[0])
        assert len(set(accepted)) == len(accepted) == (3 if oversize_item else 7)
        rejected = db.execute("""
            select b.batch_key, b.parent_key, list(i.custom_id order by i.ordinal)
            from int_scan_batches b join int_scan_batch_items i using (batch_key)
            where b.state='size_rejected' and b.status_code=413 and b.remote_batch_id is null
            group by b.batch_key, b.parent_key
        """).fetchall()
        tree = {tuple(ids): (batch_key, parent_key) for batch_key, parent_key, ids in rejected}
        root_key, parent_key = tree[tuple(posts[0])]
        assert parent_key is None
        assert tree[(first, second)][1] == tree[(third, last)][1] == root_key
        for batch_id, (_, items) in router.batches.items():
            key = items[0]["custom_id"]
            if key in posts[0]:
                pair = (first, second) if key in (first, second) else (third, last)
                assert db.execute(
                    "select parent_key from int_scan_batches where remote_batch_id=?", [batch_id]
                ).fetchone() == (tree[pair][0],)
        assert db.execute("select distinct state from int_scan_windows where work_id=?", [last]).fetchall() == [
            ("failed" if oversize_item else "active",)
        ]
        if oversize_item:
            assert db.execute(
                "select state, batch_id from int_scan_attempts where work_id=? and state='failed'", [last]
            ).fetchone() == ("failed", None)
        count = len(posts)
        assert scanner.dispatch(router, "fixture", limit=None) == (4 if oversize_item else 1)
        assert len(posts) > count
        assert all(not set(keys).intersection(accepted + [last]) for keys in posts[count:])
        all_accepted = [item["custom_id"] for _, items in router.batches.values() for item in items]
        assert len(set(all_accepted)) == len(all_accepted) == (7 if oversize_item else 8)
        count = len(posts)
        assert scanner.dispatch(router, "fixture", limit=None) == 0
        assert len(posts) == count


@pytest.mark.parametrize(("status", "ambiguous"), [(429, False), (None, True), (413, True)])
def test_post_failure_only_requeues_definitive_rate_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int | None, ambiguous: bool
) -> None:
    """Do not retry within dispatch, and do not replay an ambiguous POST later.

    :param tmp_path: Temporary location for the synthetic Silver input.
    :param monkeypatch: Fixture used to inject a POST failure.
    :param status: Gateway status, if available.
    :param ambiguous: Whether the gateway might have accepted the batch.
    """
    source, prompts = prepare_fixture(tmp_path)
    router = FakeRouter()
    failed: list[list[str]] = []

    def fail_submit(model: str, items: list[dict]) -> str:
        """Capture the attempted native POST and return a transport fault."""
        failed.append([item["custom_id"] for item in items])
        raise RouterError("Fixture POST failed", status_code=status, possibly_submitted=ambiguous)

    with duckdb.connect(":memory:") as db:
        scanner = Scanner(db)
        scanner.plan(source, "fixture", prompts)
        with monkeypatch.context() as patch:
            patch.setattr(router, "submit", fail_submit)
            with pytest.raises(RouterError, match="Fixture POST failed"):
                scanner.dispatch(router, "fixture", 8)
        assert len(failed) == 1
        (keys,) = failed
        assert len(keys) == 4
        assert db.execute(
            "select distinct state from int_scan_windows where work_id in (select unnest(?))", [keys]
        ).fetchall() == [("active" if ambiguous else "queued",)]
        if ambiguous:
            assert db.execute(
                "select state, count(*) from int_scan_attempts where work_id in (select unnest(?)) group by state",
                [keys],
            ).fetchall() == [("dispatching", 4)]
            assert db.execute("""
                select b.state, b.remote_batch_id, list(i.custom_id order by i.ordinal)
                from int_scan_batches b join int_scan_batch_items i using (batch_key)
                group by b.batch_key, b.state, b.remote_batch_id
            """).fetchall() == [("unknown", None, keys)]
        assert scanner.dispatch(router, "fixture", 8) == (4 if ambiguous else 8)
        submitted = {item["custom_id"] for _, items in router.batches.values() for item in items}
        assert submitted.intersection(keys) == (set() if ambiguous else set(keys))


def test_replanning_legacy_journal_preserves_and_skips_sync_sonnet(tmp_path: Path) -> None:
    """Do not queue a new Sonnet batch for a prompt already present as sync work."""
    source, prompts = prepare_fixture(tmp_path)
    router = FakeRouter()
    with duckdb.connect(":memory:") as db:
        scanner = Scanner(db)
        assert scanner.plan(source, "fixture", prompts) == 8
        # Simulate an older pinned sync configuration without the retired sync builder.
        sync_config = {"model": SONNET, "fixture": "historical sync configuration"}
        for run_id, prompt_name, prompt_hash in db.execute(
            "select run_id, prompt_name, prompt_hash from int_scan_runs where model=?", [SONNET]
        ).fetchall():
            legacy_id = identity("fixture", prompt_name, prompt_hash, SONNET, "sync", sync_config)
            assert legacy_id != run_id
            db.execute("update int_scan_runs set run_id=?, transport='sync' where run_id=?", [legacy_id, run_id])
            db.execute(
                "update int_scan_requests set run_id=?, work_id=sha256(? || chunk_key) where run_id=?",
                [legacy_id, legacy_id, run_id],
            )
        legacy = db.execute("select * from int_scan_runs where model=? order by run_id", [SONNET]).fetchall()

        assert scanner.plan(source, "fixture", prompts) == 8
        assert scanner.dispatch(router, "fixture", 8) == 4

        assert db.execute("select * from int_scan_runs where model=? order by run_id", [SONNET]).fetchall() == legacy
        assert db.execute(
            """
            select w.state, count(*) from int_scan_windows w join int_scan_runs r using (run_id)
            where r.model=? group by w.state
        """,
            [SONNET],
        ).fetchall() == [("queued", 4)]
        assert [model for model, _ in router.batches.values()].count(SONNET) == 0


def test_retired_neon_work_does_not_take_dispatch_slots_but_remains_pollable(tmp_path: Path) -> None:
    """Skip the earliest queued Neon work before applying the limit and poll its existing receipt.

    :param tmp_path: Temporary location for the synthetic Silver input.
    """
    source, prompts = prepare_fixture(tmp_path)
    neon = "google/gemini-4-neon"
    router = FakeRouter()
    router.quote = "The orchard is open."
    journal = str(tmp_path / "legacy-neon.duckdb")
    with duckdb.connect(journal) as db:
        scanner = Scanner(db)
        assert scanner.plan(source, "fixture", prompts) == 8
        chunk_key, source_map = db.execute("select window_id, source_map from int_windows").fetchall()[0]
        router.source_id = json.loads(source_map)[0]["source_id"]
        for state in ("queued", "submitted", "dispatching"):
            run_id = f"old-neon-{state}"
            work_id = f"work-neon-{state}"
            db.execute(
                "insert into int_scan_runs values (?, 'fixture', ?, ?, 'old-prompt', 'batch')",
                [run_id, neon, f"00-neon-{state}"],
            )
            db.execute(
                "insert into int_scan_requests (work_id, run_id, chunk_key, state) values (?, ?, ?, ?)",
                [work_id, run_id, chunk_key, "queued" if state == "queued" else "active"],
            )
            if state != "queued":
                db.execute(
                    """
                    insert into int_scan_attempts (attempt_id, work_id, state, request_hash, batch_id, reserved_usd)
                    values (?, ?, ?, 'old-request', ?, 10)
                """,
                    [work_id, work_id, state, "old-neon-batch" if state == "submitted" else None],
                )
        db.execute("insert into scan_prompts values ('old-prompt', 'Historical base', 'Historical question')")
        router.batches["old-neon-batch"] = (
            neon,
            [
                {
                    "custom_id": "work-neon-submitted",
                    "body": {
                        "response_format": {"json_schema": {"name": LEGACY_FORMAT, "schema": SCHEMA, "strict": True}}
                    },
                }
            ],
        )

        db.execute("update int_scan_attempts set reserved_usd=10000 where state='dispatching'")

    with duckdb.connect(journal) as db:
        scanner = Scanner(db)
        assert scanner.dispatch(router, "fixture", 1) == 1
        assert len(router.batches) == 2
        new_model, new_items = router.batches["batch-2"]
        assert new_model in {SONNET, SOL} and len(new_items) == 1
        assert scanner.reconcile(router, "fixture") == 2
        assert scanner.reconcile(router, "fixture") == 0
        assert router.polled.count("old-neon-batch") == 1
        assert len(router.batches) == 2
        assert scanner.dispatch(router, "fixture", 8) == 7
        assert all(model in {SONNET, SOL} for key, (model, _) in router.batches.items() if key != "old-neon-batch")
        batch_count = len(router.batches)
        assert scanner.dispatch(router, "fixture", 8) == 0
        assert len(router.batches) == batch_count
        assert db.execute("""
            select w.work_id, w.state, a.state, a.response_id
            from int_scan_windows w left join int_scan_attempts a using (work_id)
            where w.work_id like 'work-neon-%' order by w.work_id
        """).fetchall() == [
            ("work-neon-dispatching", "active", "dispatching", None),
            ("work-neon-queued", "queued", None, None),
            ("work-neon-submitted", "complete", "complete", "response-work-neon-submitted"),
        ]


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
    assert json.loads(capsys.readouterr().out) == {"work_items": 2 * len(names)}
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
