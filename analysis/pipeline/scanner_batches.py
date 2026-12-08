"""Journal native batch submissions and membership without retaining request bodies."""

import re
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from uuid import uuid4

import duckdb

from .scanner_router import BATCH_MAX_BYTES, BATCH_SUFFIX, ROUTES, _batch_item, _batch_prefix

SCHEMA = Path(__file__).with_suffix(".sql")
_DATED_MODEL = re.compile(r"(?P<slug>.+)-(?P<date>[0-9]{8}|[0-9]{4}-[0-9]{2}-[0-9]{2})")


def _is_receipt_model(requested: str, reported: str) -> bool:
    """Match an exact slug or its dated release; an explicitly dated request must match exactly.

    :param requested: Full model slug stored in the acknowledged manifest.
    :param reported: Full model slug from the provider receipt.
    :returns: Whether this receipt is for the requested provider and model family.
    """
    if reported == requested:
        return True
    release = _DATED_MODEL.fullmatch(reported)
    if not release or release["slug"] != requested or _DATED_MODEL.fullmatch(requested):
        return False
    try:
        date.fromisoformat(release["date"])
    except ValueError:
        return False
    return True


def _wire_size(model: str, batch: list[tuple[str, dict]], *, models: tuple[str, ...], callback_url: str | None) -> int:
    """Measure exactly the router's compact UTF-8 envelope, including item separators.

    :param model: Model for the entire native batch.
    :param batch: Ordered custom IDs and validated request bodies.
    :param models: Models enabled for this scanner run.
    :param callback_url: Optional webhook registered on this POST.
    :returns: Size in bytes of the payload sent to the router.
    :raises ValueError: The batch is empty, invalid, or above the wire cap.
    """
    if not batch:
        raise ValueError("Cannot journal an empty scanner batch")
    size = len(_batch_prefix(model, models=models, callback_url=callback_url)) + len(BATCH_SUFFIX) + len(batch) - 1
    seen: set[str] = set()
    for key, body in batch:
        size += len(_batch_item(model, {"custom_id": key, "body": body}, seen, models=models))
        if size > BATCH_MAX_BYTES:
            raise ValueError("Scanner batch exceeds encoded size limit")
    return size


class BatchJournal:
    """Store one local record per POST; all mutations except migration use the caller's transaction."""

    def __init__(self, db: duckdb.DuckDBPyConnection) -> None:
        """Bind a caller-owned scanner journal connection.

        :param db: Writable DuckDB connection with the scanner schema installed before migration.
        """
        self.db = db

    def migrate(self) -> None:
        """Install the batch schema and backfill acknowledged legacy receipts atomically.

        Historical rows record the earliest known attempt time, but do not invent
        wire sizes, item positions, or groupings for attempts without a receipt.

        :raises BaseException: A migration failure is propagated after rollback.
        """
        self.db.begin()
        try:
            self.db.execute(SCHEMA.read_text(encoding="utf-8"))
            self._backfill()
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def _backfill(self) -> None:
        """Recover known membership from remote batch IDs; reject contradictory legacy models."""
        self.db.execute("""
            insert into int_scan_batches (batch_key, model, remote_batch_id, item_count, state, created_at)
            select 'legacy-' || sha256(a.batch_id),
                case when count(distinct r.model) = 1 and count(r.model) = count(*) then min(r.model)
                     else error('Historical batch membership does not identify a single model') end,
                a.batch_id, count(*),
                case when bool_or(a.state = 'submitted') then 'submitted' else 'reconciled' end,
                min(a.created_at)
            from int_scan_attempts a left join int_scan_requests w using (work_id)
            left join int_scan_runs r using (run_id)
            where a.batch_id is not null and not exists (
                select 1 from int_scan_batches b where b.remote_batch_id = a.batch_id
            )
            group by a.batch_id
        """)
        self.db.execute("""
            insert into int_scan_batch_items (batch_key, custom_id, work_id, attempt_id)
            select b.batch_key, a.attempt_id, a.work_id, a.attempt_id
            from int_scan_batches b join int_scan_attempts a on a.batch_id = b.remote_batch_id
            where b.wire_bytes is null
            and not exists (
                select 1 from int_scan_batch_items i where i.batch_key = b.batch_key and i.custom_id = a.attempt_id
            )
        """)

    def claim(
        self,
        model: str,
        batch: list[tuple[str, dict]],
        *,
        parent_key: str | None = None,
        models: tuple[str, ...] = ROUTES,
        callback_url: str | None = None,
    ) -> str:
        """Record the exact batch and ordered member IDs before issuing a POST.

        :param model: Pinned model for all members.
        :param batch: Ordered work/custom IDs (also the initial attempt IDs) and bodies.
        :param parent_key: Local key of a rejected parent request, if this is a split.
        :param models: Models enabled for this scanner run.
        :param callback_url: Optional webhook included in the submitted wire envelope.
        :returns: An immutable, unique local key for this POST.
        :raises ValueError: The encoded batch is invalid or its parent has another model.
        """
        size = _wire_size(model, batch, models=models, callback_url=callback_url)
        (matched,) = self.db.execute(
            """
            select count(*) from int_scan_requests q join int_scan_runs r using (run_id)
            where q.work_id in (select unnest(?)) and r.model=?
        """,
            [[key for key, _ in batch], model],
        ).fetchall()[0]
        if matched != len(batch):
            raise ValueError("Scanner batch contains unknown work or work for a different model")
        if parent_key is not None:
            parent = self.db.execute("select model from int_scan_batches where batch_key=?", [parent_key]).fetchone()
            if parent != (model,):
                raise ValueError("Split batch must have an existing parent with the same model")
        batch_key = uuid4().hex
        self.db.execute(
            """
            insert into int_scan_batches (batch_key, model, wire_bytes, item_count, state, parent_key)
            values (?, ?, ?, ?, 'dispatching', ?)
        """,
            [batch_key, model, size, len(batch), parent_key],
        )
        self.db.executemany(
            "insert into int_scan_batch_items values (?, ?, ?, ?, ?)",
            [(batch_key, ordinal, key, key, key) for ordinal, (key, _) in enumerate(batch)],
        )
        return batch_key

    def acknowledge(self, batch_key: str, remote_batch_id: str) -> None:
        """Durably bind a POST to the provider receipt.

        :param batch_key: Immutable local batch key.
        :param remote_batch_id: Remote identifier verified by the caller.
        """
        self._require_update(
            """
            update int_scan_batches set remote_batch_id=?, state='submitted'
            where batch_key=? and state in ('dispatching', 'unknown') returning batch_key
        """,
            [remote_batch_id, batch_key],
        )

    def reject(self, batch_key: str, state: str, *, status_code: int | None = None) -> None:
        """Record a definitive gateway rejection without a remote receipt.

        :param batch_key: Immutable local batch key.
        :param state: Caller-selected audit state for the rejection.
        :param status_code: Sanitized HTTP status, when known.
        """
        self._require_update(
            """
            update int_scan_batches set state=?, status_code=?
            where batch_key=? and state='dispatching' returning batch_key
        """,
            [state, status_code, batch_key],
        )

    def unknown(self, batch_key: str) -> None:
        """Hold a POST whose acceptance is ambiguous; no automatic replay is implied.

        :param batch_key: Immutable local batch key.
        """
        self._require_update(
            """
            update int_scan_batches set state='unknown'
            where batch_key=? and state='dispatching' returning batch_key
        """,
            [batch_key],
        )

    def retarget(self, batch_key: str, work_id: str, new_attempt_id: str) -> None:
        """Maintain the attempt link after a definitive rejection renames an attempt.

        :param batch_key: Immutable local batch key.
        :param work_id: Logical work ID whose membership is unchanged.
        :param new_attempt_id: New journal ID of that same rejected attempt.
        """
        self._require_update(
            """
            update int_scan_batch_items set attempt_id=? where batch_key=? and work_id=? returning batch_key
        """,
            [new_attempt_id, batch_key, work_id],
        )

    def record_polled(self, remote_batch_id: str, state: str) -> None:
        """Record the verified state of an acknowledged batch.

        :param remote_batch_id: Provider receipt matched to this batch by the caller.
        :param state: Verified provider state.
        """
        self._require_update(
            """
            update int_scan_batches set state=? where remote_batch_id=? returning batch_key
        """,
            [state, remote_batch_id],
        )

    def verify_receipt(
        self, remote_batch_id: str, model: str, item_count: int, *, custom_ids: Iterable[str] | None = None
    ) -> None:
        """Match a receipt and, optionally, its complete result list to the immutable membership.

        :param remote_batch_id: Provider receipt being polled.
        :param model: Provider-reported model, optionally with a version suffix.
        :param item_count: Provider-reported total for the batch.
        :param custom_ids: IDs from a complete result list, regardless of response order.
        :raises ValueError: Receipt identity, model, count, or complete membership does not match.
        """
        expected = self.db.execute(
            """
            select batch_key, model, item_count from int_scan_batches where remote_batch_id=?
        """,
            [remote_batch_id],
        ).fetchone()
        if expected is None or not isinstance(model, str) or type(item_count) is not int:
            raise ValueError("Batch receipt does not match the scanner journal")
        batch_key, expected_model, expected_count = expected
        if item_count != expected_count or not _is_receipt_model(expected_model, model):
            raise ValueError("Batch receipt does not match the scanner journal")
        if custom_ids is not None:
            ids = list(custom_ids)
            members = self.db.execute("select custom_id from int_scan_batch_items where batch_key=?", [batch_key])
            if (
                len(ids) != expected_count
                or any(not isinstance(key, str) for key in ids)
                or set(ids) != {row[0] for row in members.fetchall()}
            ):
                raise ValueError("Batch result membership does not match the scanner journal")

    def _require_update(self, sql: str, params: list[str | int | None]) -> None:
        """Reject a state change that updates no journal row.

        :param sql: Parameterized update returning the affected batch key.
        :param params: Bound values for the update.
        :raises ValueError: The record was absent or in an unexpected state.
        """
        if self.db.execute(sql, params).fetchone() is None:
            raise ValueError("Scanner batch journal record absent or in an unexpected state")
