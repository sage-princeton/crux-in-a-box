"""Reconcile signed-event hints and trusted cached receipts without POSTs."""

import json
import re
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

from ...scanner import TERMINAL_BATCH_STATES, Scanner, encode, observed_cost
from ...scanner_router import SAFE_ID, RouterError
from ..phase2_webhook import EVENT_ID, EVENT_TYPES, MAX_BODY_BYTES, valid_event_id
from .storage import Storage

EVENT_KEY = re.compile(rf"events/({EVENT_ID.pattern})\.json")
RECEIPT_LIMIT = 512 * 1024 * 1024


class Poller(Protocol):
    """GET-only capability consumed by this phase."""

    def poll(self, batch_id: str) -> dict:
        """Return the gateway receipt for a known remote ID."""


def _document(payload: bytes) -> dict:
    """Decode private JSON without including it in error messages."""
    try:
        document = json.loads(payload)
    except (ValueError, RecursionError):
        raise ValueError("Invalid private scanner JSON") from None
    if not isinstance(document, dict):
        raise TypeError("Invalid private scanner JSON")
    return document


class Consumer:
    """Use one journal writer to validate, cache, and ingest acknowledged batches."""

    def __init__(self, scanner: Scanner, snapshot: str, storage: Storage, poller: Poller | None) -> None:
        """Bind a journal, snapshot, private spool and optional GET capability."""
        self.scanner, self.snapshot, self.storage, self.poller = scanner, snapshot, storage, poller

    def _open(self) -> dict[str, tuple[str, dict[str, str]]]:
        """Load open acknowledged manifests whose entire membership belongs to this snapshot."""
        rows = self.scanner.db.execute(
            """
            select b.remote_batch_id, b.model, b.item_count, i.custom_id, a.attempt_id, r.snapshot_id
            from int_scan_batches b join int_scan_batch_items i using (batch_key)
            left join int_scan_attempts a on a.attempt_id=i.attempt_id and a.work_id=i.work_id
                and a.batch_id=b.remote_batch_id
            left join int_scan_requests q on q.work_id=i.work_id
            left join int_scan_runs r on r.run_id=q.run_id and r.model=b.model
            where b.remote_batch_id is not null and b.state not in (select unnest(?))
              and exists (
                  select 1 from int_scan_batch_items i2 join int_scan_requests q2 using (work_id)
                  join int_scan_runs r2 using (run_id) where i2.batch_key=b.batch_key and r2.snapshot_id=?
              )
            order by b.remote_batch_id, i.custom_id
            """,
            [[*TERMINAL_BATCH_STATES, "reconciled"], self.snapshot],
        ).fetchall()
        manifests: dict[str, tuple[str, dict[str, str]]] = {}
        counts = {}
        for remote, model, count, custom_id, attempt, snapshot in rows:
            if snapshot != self.snapshot or attempt is None or not SAFE_ID.fullmatch(remote):
                raise ValueError("Acknowledged batch has inconsistent journal membership")
            _, members = manifests.setdefault(remote, (model, {}))
            if custom_id in members:
                raise ValueError("Acknowledged batch has inconsistent journal membership")
            members[custom_id] = attempt
            counts[remote] = count
        if any(len(members) != counts[remote] for remote, (_, members) in manifests.items()):
            raise ValueError("Acknowledged batch has inconsistent journal membership")
        return manifests

    def _notifications(self) -> set[str]:
        """Collect batch IDs named by terminal hints, without trusting their contents."""
        ids = set()
        for key in self.storage.keys("events/"):
            if (match := EVENT_KEY.fullmatch(key)) and (payload := self.storage.read(key, MAX_BODY_BYTES)) is not None:
                event = _document(payload)
                data = event.get("data")
                batch_id = data.get("id") if isinstance(data, dict) else None
                if (
                    event.get("id") == match[1]
                    and event.get("object") == "event"
                    and isinstance(event.get("type"), str)
                    and event["type"] in EVENT_TYPES
                    and type(event.get("created_at")) is int
                    and 0 < event["created_at"] < 10**12
                    and valid_event_id(batch_id)
                ):
                    ids.add(batch_id)
        return ids

    def _validate(self, remote: str, manifest: tuple[str, dict[str, str]], receipt: dict) -> int:
        """Validate identity and every returned member before the receipt can be cached."""
        model, members = manifest
        if receipt.get("id") != remote or receipt.get("model") != model:
            raise ValueError("Batch receipt does not match acknowledged ID or model")
        results = self.scanner._verify_results(remote, receipt, members)
        usage = receipt.get("usage") or {}
        if not isinstance(usage, dict):
            raise TypeError("Invalid batch usage")
        observed_cost(usage)
        for item in results.values():
            response = item.get("response")
            if response is not None and (
                not isinstance(response, dict)
                or (response.get("body") is not None and not isinstance(response["body"], dict))
            ):
                raise ValueError("Invalid batch item response")
        return len(results)

    def _receipt(
        self, remote: str, manifest: tuple[str, dict[str, str]], *, fetch: bool
    ) -> tuple[dict, int, bool] | None:
        """Load cached bytes or GET, verify, and conditionally persist an immutable receipt."""
        key = f"receipts/{remote}.json"
        cached = self.storage.read(key, RECEIPT_LIMIT)
        if cached is not None:
            receipt = _document(cached)
            if receipt.get("status") not in TERMINAL_BATCH_STATES:
                raise ValueError("Cached scanner receipt is not terminal")
        elif fetch and self.poller is not None:
            try:
                receipt = self.poller.poll(remote)
            except RouterError as error:
                if error.status_code in {404, 429}:
                    return None
                raise
            if receipt.get("status") not in TERMINAL_BATCH_STATES:
                return None
        else:
            return None
        results = self._validate(remote, manifest, receipt)
        if cached is None:
            wire = encode(receipt).encode()
            if len(wire) > RECEIPT_LIMIT:
                raise ValueError("Private scanner receipt exceeds its size limit")
            with TemporaryDirectory(prefix="scanner-receipt-") as directory:
                source = Path(directory) / "receipt.json"
                source.write_bytes(wire)
                if not self.storage.write(key, source) and self.storage.read(key, RECEIPT_LIMIT) != wire:
                    raise ValueError("Conflicting immutable scanner receipt")
        return receipt, results, cached is not None

    def run(self, *, recover_missed: bool = False) -> dict[str, int]:
        """Process notified or cached batches, optionally GET-polling other known open manifests."""
        notified = self._notifications()
        counts: Counter[str] = Counter(delivered=0, recovery=0, cached=0, pending=0, complete=0, partial=0, ingested=0)
        for remote, manifest in self._open().items():
            delivered = remote in notified
            receipt = self._receipt(remote, manifest, fetch=delivered or recover_missed)
            if receipt is None:
                counts["pending"] += 1
                continue
            payload, result_count, from_cache = receipt
            if delivered:
                counts["delivered"] += 1
            elif not from_cache:
                counts["recovery"] += 1
            counts["cached"] += from_cache
            counts["complete" if result_count == len(manifest[1]) else "partial"] += 1
            counts["ingested"] += self.scanner._ingest_batch(remote, payload)
        return dict(counts)
