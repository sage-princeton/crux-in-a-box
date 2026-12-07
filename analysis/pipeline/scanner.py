"""Plan and execute resumable analysis requests against a pinned Silver snapshot."""

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from .scan_catalog_config import RUBRICS, render_parts
from .scanner_results import EVENT_FORMAT, LEGACY_FORMAT, RESULT_SCHEMAS, validate_response
from .scanner_router import BATCH_MAX_ITEMS, ROUTES, RouterError, batch_parts, request_body, transport_for
from .window_inventory import SCHEMA as WINDOW_SCHEMA
from .window_inventory import materialize_windows

HERE = Path(__file__).parent
TABLES = tuple(f"int_scan_{name}" for name in ("runs", "windows", "attempts", "findings", "evidence", "tags"))
RESERVATION = Decimal(10)


def encode(value: Any) -> str:
    """Serialize values deterministically.

    :param value: A JSON-serializable value.
    :returns: Stable JSON text.
    """
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def identity(*parts: Any) -> str:
    """Hash an ordered tuple of scanner identity inputs.

    :param *parts: Values forming the identity.
    :returns: A hexadecimal hash.
    """
    return hashlib.sha256(encode(parts).encode()).hexdigest()


def observed_cost(usage: dict) -> Decimal | None:
    """Report one billed amount without double counting.

    :param usage: Provider usage envelope.
    :returns: Actual cost in USD, if known.
    """
    router = usage.get("cost")
    if usage.get("is_byok") is True:
        upstream = (usage.get("cost_details") or {}).get("upstream_inference_cost")
        if upstream is None or router is None:
            return None
        amount = Decimal(str(upstream)) + Decimal(str(router))
    elif router is not None:
        amount = Decimal(str(router))
    else:
        return None
    return amount if amount.is_finite() and amount >= 0 else None


class Scanner:
    """Single-writer DuckDB scanner and resumable request journal."""

    def __init__(self, connection: duckdb.DuckDBPyConnection) -> None:
        """Initialize the enrichment schema.

        :param connection: Caller-owned writable DuckDB connection.
        """
        self.db = connection
        self.db.execute(WINDOW_SCHEMA.read_text())
        self.db.execute((HERE / "scanner_schema.sql").read_text())

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Keep all changes for one state transition atomic.

        :yields: Control to the caller while the transaction is open.
        :raises BaseException: Propagates errors after rolling back.
        """
        self.db.begin()
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        else:
            self.db.commit()

    def plan(self, silver: Path, snapshot: str, prompts: Path) -> int:
        """Persist shared chunks and plan model/prompt work.

        :param silver: Immutable Silver database file.
        :param snapshot: Stable snapshot identifier.
        :param prompts: Directory of Markdown prompts.
        :returns: Number of planned items in this snapshot.
        :raises ValueError: Source identity changed or prompts are empty.
        """
        base = (prompts / "base.md").read_text().strip()
        questions = [(p.stem, p.read_text().strip()) for p in sorted(prompts.glob("*.md")) if p.name != "base.md"]
        if not base or not questions or any(not text for _, text in questions):
            raise ValueError("Supply a base prompt and at least one nonempty analysis prompt")
        return self._plan_prompts(silver, snapshot, [(name, base, question) for name, question in questions])

    def plan_catalog(
        self, silver: Path, snapshot: str, run: str, *, rubric: str | None = None, paper: Path | None = None
    ) -> int:
        """Plan the selected catalog run for one rubric or the full rubric set.

        :param silver: Immutable Silver database file.
        :param snapshot: Stable snapshot identifier.
        :param run: Catalog run identifier.
        :param rubric: Optional catalog rubric identifier; omit to plan all rubrics.
        :param paper: Optional private TOML file read by the catalog renderer.
        :returns: Number of planned items in this snapshot.
        """
        prompts = [
            (f"{run}/{name}", *render_parts(run, name, paper)) for name in (RUBRICS if rubric is None else (rubric,))
        ]
        return self._plan_prompts(silver, snapshot, prompts, result_format=EVENT_FORMAT)

    def _plan_prompts(
        self, silver: Path, snapshot: str, prompts: list[tuple[str, str, str]], *, result_format: str = LEGACY_FORMAT
    ) -> int:
        """Materialize the shared windows and plan the given rendered prompts atomically."""
        materialize_windows(self.db, silver, snapshot)
        with self.transaction():
            for name, base, question in prompts:
                self._plan_prompt(snapshot, name, base, question, result_format=result_format)
        count = self.db.execute(
            """
            select count(*) from int_scan_windows w join int_scan_runs r using (run_id) where r.snapshot_id=?
        """,
            [snapshot],
        ).fetchall()
        return int(count[0][0])

    def _plan_prompt(self, snapshot: str, name: str, base: str, question: str, *, result_format: str) -> None:
        """Version a prompt and queue one batch run per enabled model.

        :param snapshot: Snapshot identifier.
        :param name: Prompt name.
        :param base: Common instructions.
        :param question: Prompt-specific instructions.
        :param result_format: Pinned response format name.
        """
        prompt_hash = (
            identity(base, question)
            if result_format == LEGACY_FORMAT
            else identity(result_format, RESULT_SCHEMAS[result_format], base, question)
        )
        self.db.execute("insert or ignore into scan_prompts values (?, ?, ?)", [prompt_hash, base, question])
        if result_format != LEGACY_FORMAT:
            self.db.execute("insert or ignore into scan_prompt_formats values (?, ?)", [prompt_hash, result_format])
        for model in ROUTES:
            # A transport change must not silently requeue an already-planned sync question.
            if self.db.execute(
                """select 1 from int_scan_runs where snapshot_id=? and prompt_name=? and prompt_hash=?
                and model=? and transport='sync' limit 1""",
                [snapshot, name, prompt_hash, model],
            ).fetchall():
                continue
            transport = transport_for(model)
            config = request_body(model, "prefix", "question", batch=True, result_format=result_format)
            run_id = identity(snapshot, name, prompt_hash, model, transport, config)
            self.db.execute(
                "insert or ignore into int_scan_runs values (?, ?, ?, ?, ?, ?)",
                [run_id, snapshot, model, name, prompt_hash, transport],
            )
            self.db.execute(
                """
                insert or ignore into int_scan_windows (work_id, run_id, chunk_key, state)
                select sha256(? || window_id), ?, window_id, 'queued' from int_windows where snapshot_id=?
            """,
                [run_id, run_id, snapshot],
            )

    def dispatch(self, router: Any, snapshot: str, ceiling: Decimal, limit: int) -> int:
        """Claim bounded work and submit it once.

        :param router: Native batch transport.
        :param snapshot: Snapshot whose queued items may run.
        :param ceiling: Spend reservation ceiling in USD.
        :param limit: Maximum work items per dispatch.
        :returns: Number of submitted items.
        :raises ValueError: Invalid spend ceiling or item limit.
        :raises RouterError: The provider could not accept the request.
        """
        if not ceiling.is_finite() or ceiling < 0 or limit < 1:
            raise ValueError("Require a finite nonnegative spend ceiling and positive request limit")
        spent = self.db.execute(
            """
            with scoped as (
                select a.* from int_scan_attempts a join int_scan_windows w using (work_id)
                join int_scan_runs r using (run_id) where r.snapshot_id=?
            ), spend as (
                select coalesce(a.cost_usd, a.reserved_usd) amount from scoped a
                left join scan_batch_usage b using (batch_id) where b.cost_usd is null
                union all
                select b.cost_usd from scan_batch_usage b where b.cost_usd is not null
                and exists (select 1 from scoped a where a.batch_id=b.batch_id)
            ) select coalesce(sum(amount), 0) from spend
        """,
            [snapshot],
        ).fetchall()[0][0]
        available = min(limit, int(max(Decimal(0), ceiling - spent) // RESERVATION))
        if not available:
            return 0
        work = self.db.execute(
            """
            select w.work_id, r.model, c.chunk_key, p.prompt_hash
            from int_scan_windows w join int_scan_runs r using (run_id)
            join scan_chunks c using (chunk_key) join scan_prompts p using (prompt_hash)
            where r.snapshot_id=? and r.transport='batch' and r.model in (select unnest(?)) and w.state='queued'
            order by c.ordinal, r.prompt_name, r.model, w.work_id limit ?
        """,
            [snapshot, list(ROUTES), available],
        ).fetchall()
        for model in ROUTES:
            items = [(key, chunk, prompt) for key, route, chunk, prompt in work if route == model]
            for offset in range(0, len(items), BATCH_MAX_ITEMS):
                rendered = self._render_batch(model, items[offset : offset + BATCH_MAX_ITEMS])
                for batch in batch_parts(model, rendered):
                    self._submit_batch(router, model, batch)
        return len(work)

    def _render_batch(self, model: str, items: list[tuple[str, str, str]]) -> list[tuple[str, dict]]:
        """Render at most one job, sharing each window prefix across its questions.

        :param model: Pinned batch model.
        :param items: Ordered work, chunk and prompt keys.
        :returns: Stable custom IDs and native batch bodies.
        """
        prompts: dict[str, tuple] = {}
        prefixes: dict[tuple[str, str], str] = {}
        result = []
        for key, chunk, prompt in items:
            if prompt not in prompts:
                prompts[prompt] = self.db.execute(
                    """select base,question,result_format from scan_prompts left join scan_prompt_formats
                    using(prompt_hash) where prompt_hash=?""",
                    [prompt],
                ).fetchall()[0]
            base, question, result_format = prompts[prompt]
            if (chunk, base) not in prefixes:
                text, source_map = self.db.execute(
                    "select log_text,source_map from scan_chunks where chunk_key=?", [chunk]
                ).fetchall()[0]
                sources = "\n".join(f"{s['source_id']}: {s['start']}–{s['end']}" for s in json.loads(source_map))
                prefixes[chunk, base] = (
                    f"{base}\n\nPayload IDs and window byte ranges:\n{sources}\n\n<log_window>\n{text}\n</log_window>"
                )
            body = request_body(
                model, prefixes[chunk, base], question, batch=True, result_format=result_format or LEGACY_FORMAT
            )
            result.append((key, body))
        return result

    def _submit_batch(self, router: Any, model: str, batch: list[tuple[str, dict]]) -> None:
        """Claim one model's items before POST; durably link all items to the acknowledgement.

        :param router: OpenRouter batch transport.
        :param model: Single model for all items.
        :param batch: Sized list of work IDs and rendered bodies.
        :raises RouterError: POST failed; ambiguous outcomes remain held, never blindly replayed.
        """
        self._claim(batch)
        try:
            batch_id = router.submit(model, [{"custom_id": key, "body": body} for key, body in batch])
        except RouterError as error:
            if not error.possibly_submitted and error.status_code == 429:
                with self.transaction():
                    for key, _ in batch:
                        self.db.execute(
                            """update int_scan_attempts set attempt_id=work_id||':429:'||uuid()::varchar,
                            state='rate_limited',cost_usd=0,reserved_usd=0,finished_at=current_timestamp
                            where attempt_id=?""",
                            [key],
                        )
                        self.db.execute("update int_scan_windows set state='queued' where work_id=?", [key])
            elif not error.possibly_submitted:
                for key, _ in batch:
                    self.finish(key, {}, f"Route rejected batch (HTTP {error.status_code})")
            raise
        with self.transaction():
            self.db.executemany(
                "update int_scan_attempts set batch_id=?, state='submitted' where attempt_id=?",
                [(batch_id, key) for key, _ in batch],
            )

    def _claim(self, work: list[tuple[str, dict]]) -> None:
        """Journal request identities before sending.

        :param work: Request bodies keyed by logical work identity.
        """
        with self.transaction():
            for work_id, body in work:
                self.db.execute(
                    """
                    insert into int_scan_attempts (attempt_id, work_id, state, request_hash, reserved_usd)
                    values (?, ?, 'dispatching', ?, ?)
                """,
                    [work_id, work_id, identity(body), RESERVATION],
                )
                self.db.execute("update int_scan_windows set state='active' where work_id=?", [work_id])

    def reconcile(self, router: Any, snapshot: str) -> int:
        """Poll known batches and reconcile by item identity.

        :param router: Batch transport.
        :param snapshot: Snapshot whose batches are eligible.
        :returns: Number of newly reconciled attempts.
        :raises ValueError: A terminal batch has inconsistent item IDs.
        """
        batches = self.db.execute(
            """
            select distinct a.batch_id,r.model from int_scan_attempts a join int_scan_windows w using (work_id)
            join int_scan_runs r using (run_id) where r.snapshot_id=? and a.state='submitted'
        """,
            [snapshot],
        ).fetchall()
        count = 0
        for batch_id, model in batches:
            try:
                batch = router.poll(batch_id)
            except RouterError as error:
                if error.status_code in {404, 429}:
                    continue  # Receipt propagation and GET throttles never trigger POST.
                raise
            ids = {
                row[0]
                for row in self.db.execute(
                    "select attempt_id from int_scan_attempts where batch_id=?", [batch_id]
                ).fetchall()
            }
            actual_model = batch.get("model") or ""
            if (
                batch.get("id") != batch_id
                or not (actual_model == model or actual_model.startswith(model + "-"))
                or (batch.get("request_counts") or {}).get("total") != len(ids)
            ):
                raise ValueError("Batch receipt does not match expected model or membership count")
            if batch["status"] not in {"completed", "failed", "expired", "cancelled"}:
                continue
            results = {}
            for item in batch.get("results") or []:
                key = item["custom_id"]
                if key not in ids or key in results:
                    raise ValueError("Unexpected or duplicate batch item ID")
                results[key] = item
            if batch["status"] == "completed" and set(results) != ids:
                raise ValueError("Completed batch has missing results; do not resubmit")
            self.db.execute(
                "insert or replace into scan_batch_usage values (?, ?, ?)",
                [batch_id, observed_cost(batch.get("usage") or {}), encode(batch.get("usage"))],
            )
            for key in sorted(ids):
                item = results.get(key, {})
                reply = item.get("response") or {}
                error = None if reply.get("status_code") == 200 else "Batch item failed or unavailable"
                count += self.finish(key, reply.get("body") or {}, error)
        return count

    def finish(self, work_id: str, body: dict, error: str | None = None) -> int:
        """Atomically record one result, including rejected findings.

        :param work_id: Attempt identity.
        :param body: Completion envelope.
        :param error: Optional sanitized transport error.
        :returns: One if the attempt changed, zero on replay.
        :raises ValueError: The attempt does not exist.
        """
        item = self.db.execute(
            """
            select a.state, c.log_text, c.source_map, f.result_format, r.prompt_name from int_scan_attempts a
            join int_scan_windows w using (work_id) join scan_chunks c using (chunk_key)
            join int_scan_runs r using (run_id) left join scan_prompt_formats f using (prompt_hash)
            where a.attempt_id=?
        """,
            [work_id],
        ).fetchone()
        if item is None:
            raise ValueError("Unknown attempt")
        if item[0] not in {"dispatching", "submitted"}:
            return 0
        findings: list[dict] = []
        saturated = False
        if not error:
            try:
                findings, saturated = validate_response(
                    body, item[1], json.loads(item[2]), result_format=item[3] or LEGACY_FORMAT
                )
            except (KeyError, TypeError, ValueError):
                error = "Invalid or incomplete scanner response"
        usage = body.get("usage") or {}
        state = "failed" if error else "partial" if any(f["state"] == "quarantined" for f in findings) else "complete"
        with self.transaction():
            for ordinal, finding in enumerate(findings):
                rubric = item[4].split("/", 1)[1] if item[3] == EVENT_FORMAT else None
                self._save_finding(work_id, ordinal, finding, rubric)
            self.db.execute(
                """
                update int_scan_attempts set state=?, response_id=?, cost_usd=?, usage=?, response=?,
                error=?, finished_at=current_timestamp where attempt_id=?
            """,
                [state, body.get("id"), observed_cost(usage), encode(usage), encode(body), error, work_id],
            )
            self.db.execute(
                "update int_scan_windows set state=?, saturated=? where work_id=?", [state, saturated, work_id]
            )
        return 1

    def _save_finding(self, attempt: str, ordinal: int, finding: dict, rubric: str | None = None) -> None:
        """Persist a finding and its validated evidence links.

        :param attempt: Originating attempt identity.
        :param ordinal: Position in the response.
        :param finding: Validated or quarantined finding envelope.
        :param rubric: Selected catalog category; legacy responses supply their own category.
        """
        key, row = identity(attempt, ordinal), finding["row"]
        category = rubric or (row.get("category") if isinstance(row, dict) else None)
        category = category if isinstance(category, str) else None
        self.db.execute(
            "insert into int_scan_findings values (?, ?, ?, 'unreviewed', ?, ?)",
            [key, attempt, finding["state"], category, encode(row)],
        )
        for index, evidence in enumerate(finding["evidence"]):
            columns = (
                "project_id",
                "observation_id",
                "payload_id",
                "field",
                "source_sha256",
                "byte_start",
                "byte_end",
                "quote",
            )
            self.db.execute(
                "insert into int_scan_evidence values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [key, index, *(evidence[column] for column in columns)],
            )
        if finding["state"] == "validated":
            for tag in sorted(set(row.get("tags", []))):
                self.db.execute("insert into int_scan_tags values (?, ?)", [key, tag])

    def export(self, directory: Path) -> None:
        """Export Silver relations and Gold groups as Parquet.

        :param directory: New output directory to create.
        """
        directory.mkdir(parents=True, exist_ok=False)
        for table in (*TABLES, "scan_batch_usage", "gold_scan_events"):
            self.db.execute(
                f"copy {table} to ? (format parquet, compression zstd)", [str(directory / (table + ".parquet"))]
            )
