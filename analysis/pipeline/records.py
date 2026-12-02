"""Canonical source-record representations used to prove archive fidelity."""

import hashlib
import json
from collections import Counter
from typing import Any

PROJECT_ID = "cmtt04tkw03sgad0d26k5qm9d"
FIELDS = "core,basic,time,io,metadata,model,usage,prompt,metrics,trace_context"
Record = dict[str, Any]


def encoded(value: Any) -> str:
    """Serialize JSON without changing keys, nested values, or Unicode.

    :param value: JSON-compatible source value.
    :returns: A deterministic JSON representation.
    """
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value: Any) -> str:
    """Hash a source value for comparison without exposing its contents.

    :param value: JSON-compatible source value.
    :returns: SHA-256 of its canonical representation.
    """
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def identity(record: Record) -> str:
    """Identify an observation revision without reading its large payload.

    :param record: Langfuse observation with its original fields.
    :returns: Canonical project, observation, start, and revision identity.
    """
    return encoded([record["projectId"], record["id"], record["startTime"], record.get("updatedAt")])


def multiset_digest(values: Counter[str]) -> str:
    """Summarize a record multiset while retaining duplicate multiplicity.

    :param values: Identity or payload hashes and occurrence counts.
    :returns: Stable SHA-256 independent of page boundaries and ordering.
    """
    return fingerprint(sorted(values.items()))


def bronze_row(record: Record, ordinal: int) -> Record:
    """Wrap a complete source record without flattening or deduplicating it.

    :param record: Original observation, including all requested fields.
    :param ordinal: Source occurrence number in this export.
    :returns: Queryable envelope plus the lossless source JSON.
    """
    return {
        "source_row": ordinal,
        "project_id": record["projectId"],
        "observation_id": record["id"],
        "trace_id": record["traceId"],
        "updated_at": record.get("updatedAt"),
        "source_sha256": fingerprint(record),
        "source_json": encoded(record),
    }
