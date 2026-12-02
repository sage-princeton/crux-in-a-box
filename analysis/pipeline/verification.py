"""Verify observation identity, duplicate multiplicity, and source JSON fidelity."""

import json
from collections import Counter
from typing import Any

from pyarrow import parquet

from .records import fingerprint, identity, multiset_digest


def inspect_parquet(paths: list[str]) -> dict[str, Any]:
    """Read every archived row and validate its original source value.

    :param paths: Task-local Parquet files to inspect, including all source rows.
    :returns: Counts, identity/hash multisets, and a stable source digest.
    :raises ValueError: Corrupt payload, envelope mismatch, or repeated source ordinal.
    """
    identities: Counter[str] = Counter()
    payloads: Counter[str] = Counter()
    ordinals: set[int] = set()
    for path in paths:
        for batch in parquet.ParquetFile(path).iter_batches(batch_size=32):
            for row in batch.to_pylist():
                record = json.loads(row["source_json"])
                if fingerprint(record) != row["source_sha256"] or any(
                    row[column] != record.get(field)
                    for column, field in [
                        ("project_id", "projectId"),
                        ("observation_id", "id"),
                        ("trace_id", "traceId"),
                        ("updated_at", "updatedAt"),
                    ]
                ):
                    raise ValueError("Parquet payload or envelope differs from its source")
                if row["source_row"] in ordinals:
                    raise ValueError("Parquet contains a repeated source occurrence")
                ordinals.add(row["source_row"])
                identities[identity(record)] += 1
                payloads[row["source_sha256"]] += 1
    return {
        "count": sum(payloads.values()),
        "identities": identities,
        "payloads": payloads,
        "source_digest": multiset_digest(payloads),
    }
