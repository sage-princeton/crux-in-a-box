"""Plan and execute resumable analysis requests against a pinned Silver snapshot."""

import hashlib
import json
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from .scan_catalog_config import RUBRICS, render_parts
from .scanner_batches import BatchJournal
from .scanner_results import EVENT_FORMAT, LEGACY_FORMAT, RESULT_SCHEMAS, validate_response
from .scanner_router import ROUTES, RouterError, batch_parts, request_body, transport_for
from .window_inventory import initialize_windows, load_window, materialize_windows

HERE = Path(__file__).parent
TABLES = (
    "int_windows",
    "int_scan_runs",
    "int_scan_requests",
    "int_scan_attempts",
    "int_scan_batches",
    "int_scan_batch_items",
    "int_scan_findings",
    "int_scan_evidence",
    "int_scan_tags",
    "scan_batch_usage",
    "gold_scan_events",
)
TERMINAL_BATCH_STATES = ("completed", "failed", "expired", "cancelled")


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


def export_scanner(connection: duckdb.DuckDBPyConnection, directory: Path) -> None:
    """Export initialized scanner relations to Parquet without modifying the database.

    :param connection: Caller-owned connection to a scanner journal; may be read-only.
    :param directory: New output directory to create.
    """
    directory.mkdir(parents=True, exist_ok=False)
    for table in TABLES:
        connection.execute(
            f"copy {table} to ? (format parquet, compression zstd)", [str(directory / (table + ".parquet"))]
        )


class Scanner:
    """Single-writer DuckDB scanner and resumable request journal."""

    def __init__(
        self,
        connection: duckdb.DuckDBPyConnection,
        *,
        checkpoint: Callable[[], None] | None = None,
        models: tuple[str, ...] = ROUTES,
        callback_url: str | None = None,
    ) -> None:
        """Initialize the enrichment schema.

        :param connection: Caller-owned writable DuckDB connection.
        :param checkpoint: Optional callback that durably saves the committed journal before each POST,
            after its outcome, and after each terminal batch is ingested. Raise on any save failure.
        :param models: Models enabled for this run; defaults to the production routes.
        :param callback_url: Optional webhook included in native batch wire sizing.
        """
        self.db = connection
        self._checkpoint = checkpoint
        self._models, self._callback_url = models, callback_url
        initialize_windows(self.db)
        with self.transaction():
            self._migrate_requests()
            self.db.execute((HERE / "scanner_schema.sql").read_text())
        self.batches = BatchJournal(self.db)
        self.batches.migrate()

    def _migrate_requests(self) -> None:
        """Rename the legacy request table in place, without losing constraints or IDs.

        :raises ValueError: The current schema has conflicting scanner relations.
        """
        relations = dict(
            self.db.execute("""
            select lower(table_name), table_type from information_schema.tables
            where table_catalog=current_database() and table_schema=current_schema()
                and lower(table_name) in ('int_scan_windows', 'int_scan_requests')
        """).fetchall()
        )
        legacy = relations.get("int_scan_windows")
        canonical = relations.get("int_scan_requests")
        if (legacy == "BASE TABLE" and canonical is not None) or canonical not in {None, "BASE TABLE"}:
            raise ValueError("Conflicting scanner relations: int_scan_windows and int_scan_requests")
        if legacy != "BASE TABLE":
            return
        catalog, schema = self.db.execute("select current_database(), current_schema()").fetchall()[0]
        namespace = ".".join('"' + part.replace('"', '""') + '"' for part in (catalog, schema))
        # The schema recreates this generated view against the renamed table.
        self.db.execute(f"drop view if exists {namespace}.gold_scan_events")
        self.db.execute(f"alter table {namespace}.int_scan_windows rename to int_scan_requests")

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
        """Materialize the shared windows and plan the given rendered prompts atomically.

        :param silver: Immutable Silver database file.
        :param snapshot: Stable snapshot identifier.
        :param prompts: Names, prefixes and questions for the prompts to plan.
        :param result_format: Pinned response format name.
        :returns: Number of planned items in the snapshot.
        """
        materialize_windows(self.db, silver, snapshot)
        with self.transaction():
            for name, base, question in prompts:
                self._plan_prompt(snapshot, name, base, question, result_format=result_format)
        count = self.db.execute(
            """
            select count(*) from int_scan_requests w join int_scan_runs r using (run_id) where r.snapshot_id=?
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
        for model in self._models:
            # A transport change must not silently requeue an already-planned sync question.
            if self.db.execute(
                """select 1 from int_scan_runs where snapshot_id=? and prompt_name=? and prompt_hash=?
                and model=? and transport='sync' limit 1""",
                [snapshot, name, prompt_hash, model],
            ).fetchall():
                continue
            transport = transport_for(model, models=self._models)
            config = request_body(
                model, "prefix", "question", batch=True, result_format=result_format, models=self._models
            )
            run_id = identity(snapshot, name, prompt_hash, model, transport, config)
            self.db.execute(
                "insert or ignore into int_scan_runs values (?, ?, ?, ?, ?, ?)",
                [run_id, snapshot, model, name, prompt_hash, transport],
            )
            self.db.execute(
                """
                insert or ignore into int_scan_requests (work_id, run_id, chunk_key, state)
                select sha256(? || window_id), ?, window_id, 'queued' from int_windows where snapshot_id=?
            """,
                [run_id, run_id, snapshot],
            )

    def dispatch(self, router: Any, snapshot: str, limit: int | None = None) -> int:
        """Claim bounded work and submit it once.

        Provider and checkpoint failures propagate to the caller.

        :param router: Native batch transport.
        :param snapshot: Snapshot whose queued items may run.
        :param limit: Optional total item limit for this invocation, independent of native batch sizing.
        :returns: Number of submitted items.
        :raises ValueError: Invalid item limit.
        """
        if limit is not None and limit < 1:
            raise ValueError("Require a positive request limit")
        work = self.db.execute(
            """
            select w.work_id, r.model, w.chunk_key, p.prompt_hash
            from int_scan_requests w join int_scan_runs r using (run_id)
            join int_windows c on c.window_id=w.chunk_key join scan_prompts p using (prompt_hash)
            where r.snapshot_id=? and r.transport='batch' and r.model in (select unnest(?)) and w.state='queued'
            order by c.ordinal, r.prompt_name, r.model, w.work_id limit ?
        """,
            [snapshot, list(self._models), limit],
        ).fetchall()
        for model in self._models:
            items = ((key, chunk, prompt) for key, route, chunk, prompt in work if route == model)
            for batch in batch_parts(
                model, self._render_batch(model, items), models=self._models, callback_url=self._callback_url
            ):
                self._submit_batch(router, model, batch)
        return len(work)

    def _render_batch(self, model: str, items: Iterable[tuple[str, str, str]]) -> Iterator[tuple[str, dict]]:
        """Stream a model's items, sharing prefixes within the current window.

        :param model: Pinned batch model.
        :param items: Ordered work, chunk and prompt keys.
        :yields: Stable custom IDs and native batch bodies.
        """
        prompts: dict[str, tuple] = {}
        prefixes: dict[str, str] = {}
        current_chunk = None
        for key, chunk, prompt in items:
            if prompt not in prompts:
                prompts[prompt] = self.db.execute(
                    """select base,question,result_format from scan_prompts left join scan_prompt_formats
                    using(prompt_hash) where prompt_hash=?""",
                    [prompt],
                ).fetchall()[0]
            base, question, result_format = prompts[prompt]
            if chunk != current_chunk:
                text, source_map = load_window(self.db, chunk)
                sources = "\n".join(f"{s['source_id']}: {s['start']}–{s['end']}" for s in json.loads(source_map))
                prefixes.clear()
                current_chunk = chunk
            if base not in prefixes:
                prefixes[base] = (
                    f"{base}\n\nPayload IDs and window byte ranges:\n{sources}\n\n<log_window>\n{text}\n</log_window>"
                )
            yield (
                key,
                request_body(
                    model,
                    prefixes[base],
                    question,
                    batch=True,
                    result_format=result_format or LEGACY_FORMAT,
                    models=self._models,
                ),
            )

    def _submit_batch(
        self, router: Any, model: str, batch: list[tuple[str, dict]], *, parent_key: str | None = None
    ) -> None:
        """Claim one model's items before POST; durably link all items to the acknowledgement.

        :param router: OpenRouter batch transport.
        :param model: Single model for all items.
        :param batch: Sized list of work IDs and rendered bodies.
        :param parent_key: Rejected POST that was split to produce this batch.
        :raises RouterError: POST failed; ambiguous outcomes remain held, never blindly replayed.
        :raises BaseException: An unexpected interruption or failure occurred while submitting.
        """
        batch_key = self._claim(model, batch, parent_key=parent_key)
        # The restored journal must hold these attempts even if this runner dies during POST.
        self._save_checkpoint()
        try:
            batch_id = router.submit(model, [{"custom_id": key, "body": body} for key, body in batch])
        except RouterError as error:
            split = not error.possibly_submitted and error.status_code == 413 and len(batch) > 1
            if error.possibly_submitted:
                with self.transaction():
                    self.batches.unknown(batch_key)
            elif split:
                self._release_rejected(batch_key, 413, "size_rejected")
            elif error.status_code == 429:
                self._release_rejected(batch_key, 429, "rate_limited")
            else:
                self._fail_rejected(batch_key, error.status_code)
            self._save_checkpoint()
            if not split:
                raise
            midpoint = len(batch) // 2
            self._submit_batch(router, model, batch[:midpoint], parent_key=batch_key)
            self._submit_batch(router, model, batch[midpoint:], parent_key=batch_key)
            return
        except BaseException:
            with self.transaction():
                self.batches.unknown(batch_key)
            self._save_checkpoint()
            raise
        with self.transaction():
            self.batches.acknowledge(batch_key, batch_id)
            self.db.execute(
                """update int_scan_attempts set batch_id=?, state='submitted' where attempt_id in
                (select attempt_id from int_scan_batch_items where batch_key=?)""",
                [batch_id, batch_key],
            )
        self._save_checkpoint()

    def _save_checkpoint(self) -> None:
        """Publish a committed batch transition, propagating any save failure to the caller."""
        if self._checkpoint is not None:
            self._checkpoint()

    def _release_rejected(self, batch_key: str, status: int, state: str) -> None:
        """Keep the declined POST in the journal and release its work IDs for a new claim.

        :param batch_key: Local batch manifest identity.
        :param status: HTTP code that established nonacceptance.
        :param state: Audit label for the declined attempt.
        """
        with self.transaction():
            self.batches.reject(batch_key, state, status_code=status)
            attempts = self.db.execute(
                """update int_scan_attempts set attempt_id=work_id||?||uuid()::varchar,
                state=?,cost_usd=0,reserved_usd=0,finished_at=current_timestamp where attempt_id in
                (select attempt_id from int_scan_batch_items where batch_key=?) returning work_id, attempt_id""",
                [f":{status}:", state, batch_key],
            ).fetchall()
            for work_id, attempt_id in attempts:
                self.batches.retarget(batch_key, work_id, attempt_id)
            self.db.execute(
                """update int_scan_requests set state='queued' where work_id in
                (select work_id from int_scan_batch_items where batch_key=?)""",
                [batch_key],
            )

    def _fail_rejected(self, batch_key: str, status: int | None) -> None:
        """Record definitive nonretryable rejection of all members in one transaction.

        :param batch_key: Local batch manifest identity.
        :param status: HTTP rejection status, if known.
        """
        error = "Route rejected batch" if status is None else f"Route rejected batch (HTTP {status})"
        with self.transaction():
            self.batches.reject(batch_key, "rejected", status_code=status)
            self.db.execute(
                """update int_scan_attempts set state='failed',cost_usd=0,reserved_usd=0,error=?,
                finished_at=current_timestamp where attempt_id in
                (select attempt_id from int_scan_batch_items where batch_key=?)""",
                [error, batch_key],
            )
            self.db.execute(
                """update int_scan_requests set state='failed' where work_id in
                (select work_id from int_scan_batch_items where batch_key=?)""",
                [batch_key],
            )

    def _claim(self, model: str, batch: list[tuple[str, dict]], *, parent_key: str | None) -> str:
        """Journal the batch manifest and attempt identities before sending.

        :param model: Pinned model for the POST.
        :param batch: Request bodies keyed by logical work identity.
        :param parent_key: Rejected parent POST, if any.
        :returns: Local batch manifest identity.
        """
        with self.transaction():
            self.db.executemany(
                """insert into int_scan_attempts (attempt_id, work_id, state, request_hash, reserved_usd)
                values (?, ?, 'dispatching', ?, 0)""",
                [(key, key, identity(body)) for key, body in batch],
            )
            batch_key = self.batches.claim(
                model, batch, parent_key=parent_key, models=self._models, callback_url=self._callback_url
            )
            self.db.execute(
                """update int_scan_requests set state='active' where work_id in
                (select work_id from int_scan_batch_items where batch_key=?)""",
                [batch_key],
            )
        return batch_key

    def reconcile(self, router: Any, snapshot: str) -> int:
        """Poll known batches and reconcile by item identity.

        A mismatched receipt, inconsistent membership or failed checkpoint save aborts reconciliation.

        :param router: Batch transport.
        :param snapshot: Snapshot whose batches are eligible.
        :returns: Number of newly reconciled attempts.
        :raises RouterError: The provider rejected a poll with a nontemporary error.
        """
        batches = self.db.execute(
            """
            select distinct b.remote_batch_id from int_scan_batches b join int_scan_batch_items i using (batch_key)
            join int_scan_requests w using (work_id) join int_scan_runs r using (run_id)
            where r.snapshot_id=? and b.remote_batch_id is not null
                and b.state not in (select unnest(?))
        """,
            [snapshot, [*TERMINAL_BATCH_STATES, "reconciled"]],
        ).fetchall()
        count = 0
        for (batch_id,) in batches:
            try:
                batch = router.poll(batch_id)
            except RouterError as error:
                if error.status_code in {404, 429}:
                    continue  # Receipt propagation and GET throttles never trigger POST.
                raise
            count += self._ingest_batch(batch_id, batch)
        return count

    def _ingest_batch(self, batch_id: str, batch: dict) -> int:
        """Verify membership, then finish attempts before closing the manifest.

        :param batch_id: Remote ID the scanner requested.
        :param batch: Provider receipt and any results.
        :returns: Number of newly reconciled attempts.
        :raises ValueError: The receipt or membership does not match the manifest.
        """
        status = batch.get("status")
        if batch.get("id") != batch_id or not isinstance(status, str) or not status or status == "reconciled":
            raise ValueError("Invalid batch receipt ID or status")
        members = dict(
            self.db.execute(
                """
                select i.custom_id, i.attempt_id from int_scan_batches b join int_scan_batch_items i using (batch_key)
                join int_scan_attempts a on a.attempt_id=i.attempt_id and a.work_id=i.work_id
                join int_scan_requests w on w.work_id=i.work_id
                where b.remote_batch_id=?
                """,
                [batch_id],
            ).fetchall()
        )
        results = self.verify_results(batch_id, batch, members)
        if status not in TERMINAL_BATCH_STATES:
            with self.transaction():
                self.batches.record_polled(batch_id, status)
            return 0

        cost = observed_cost(batch.get("usage") or {})
        usage = encode(batch.get("usage"))
        count = 0
        for key, attempt_id in sorted(members.items()):
            reply = results.get(key, {}).get("response") or {}
            error = None if reply.get("status_code") == 200 else "Batch item failed or unavailable"
            count += self.finish(attempt_id, reply.get("body") or {}, error)
        # A crash during ingest leaves the receipt open, even after the final attempt commits.
        with self.transaction():
            self.db.execute(
                "insert or replace into scan_batch_usage values (?, ?, ?)",
                [batch_id, cost, usage],
            )
            self.batches.record_polled(batch_id, status)
        self._save_checkpoint()
        return count

    def verify_results(self, batch_id: str, batch: dict, members: dict[str, str]) -> dict[str, dict]:
        """Validate receipt metadata and all reported IDs, requiring every result on completion.

        :param batch_id: Remote ID the scanner requested.
        :param batch: Provider receipt and any results.
        :param members: Immutable custom IDs mapped to their linked attempts.
        :returns: Provider results keyed by custom ID.
        :raises ValueError: Receipt metadata, a membership link or a custom ID is inconsistent.
        """
        if batch.get("id") != batch_id:
            raise ValueError("Batch receipt does not match acknowledged ID")
        counts = batch.get("request_counts")
        total = counts.get("total") if isinstance(counts, dict) else None
        model = batch.get("model")
        if not isinstance(model, str) or type(total) is not int or total != len(members):
            raise ValueError("Batch receipt does not match model or attempt membership count")
        items = batch.get("results")
        if items is not None and not isinstance(items, list):
            raise ValueError("Invalid batch result list")
        results = {}
        for item in [] if items is None else items:
            key = item.get("custom_id") if isinstance(item, dict) else None
            if not isinstance(key, str) or key not in members or key in results:
                raise ValueError("Unexpected or duplicate batch item ID")
            results[key] = item
        self.batches.verify_receipt(
            batch_id, model, total, custom_ids=results if batch["status"] == "completed" else None
        )
        return results

    def finish(self, work_id: str, body: dict, error: str | None = None) -> int:
        """Atomically record one result, including rejected findings.

        :param work_id: Attempt identity.
        :param body: Completion envelope.
        :param error: Optional sanitized transport error.
        :returns: One if the attempt changed, zero on replay.
        :raises ValueError: The attempt does not exist or its pinned source cannot be reconstructed.
        """
        item = self.db.execute(
            """
            select a.state, w.work_id, w.chunk_key, f.result_format, r.prompt_name from int_scan_attempts a
            join int_scan_requests w using (work_id)
            join int_scan_runs r using (run_id) left join scan_prompt_formats f using (prompt_hash)
            where a.attempt_id=?
        """,
            [work_id],
        ).fetchone()
        if item is None:
            raise ValueError("Unknown attempt")
        attempt_state, request_id, chunk_key, result_format, prompt_name = item
        if attempt_state not in {"dispatching", "submitted"}:
            return 0
        findings: list[dict] = []
        saturated = False
        if not error:
            text, source_map = load_window(self.db, chunk_key)
            sources = json.loads(source_map)
            try:
                findings, saturated = validate_response(
                    body, text, sources, result_format=result_format or LEGACY_FORMAT
                )
            except (KeyError, TypeError, ValueError):
                error = "Invalid or incomplete scanner response"
        usage = body.get("usage") or {}
        state = "failed" if error else "partial" if any(f["state"] == "quarantined" for f in findings) else "complete"
        with self.transaction():
            rubric = prompt_name.split("/", 1)[1] if result_format == EVENT_FORMAT else None
            for ordinal, finding in enumerate(findings):
                self._save_finding(work_id, ordinal, finding, rubric)
            self.db.execute(
                """
                update int_scan_attempts set state=?, response_id=?, cost_usd=?, usage=?, response=?,
                error=?, finished_at=current_timestamp where attempt_id=?
            """,
                [state, body.get("id"), observed_cost(usage), encode(usage), encode(body), error, work_id],
            )
            self.db.execute(
                "update int_scan_requests set state=?, saturated=? where work_id=?", [state, saturated, request_id]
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
        export_scanner(self.db, directory)
