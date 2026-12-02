"""Encode and recover content-addressed JSON values without changing source types."""

import json
from typing import Any

from .records import Record, encoded, fingerprint


def payload_row(value: Any) -> Record:
    """Represent one original JSON value without parsing opaque string contents.

    :param value: Original input or output, including null and nested JSON values.
    :returns: Content-addressed payload with a reversible body and source type.
    """
    body = value if isinstance(value, str) else encoded(value)
    return {
        "payload_id": fingerprint(value),
        "value_type": type(value).__name__,
        "body": body,
        "byte_length": len(body.encode()),
    }


def payload_value(row: Record) -> Any:
    """Recover the original value from a stored payload row.

    :param row: Payload row containing a source type and reversible body.
    :returns: Original JSON value, retaining strings as strings.
    """
    return row["body"] if row["value_type"] == "str" else json.loads(row["body"])
