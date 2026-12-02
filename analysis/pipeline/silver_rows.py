"""Project original observations into queryable rows and lossless payload values."""

import json
from typing import Any

import pyarrow as arrow

from .records import Record, encoded, fingerprint

TEXT_FIELDS = {
    "project_id": "projectId",
    "observation_id": "id",
    "trace_id": "traceId",
    "parent_observation_id": "parentObservationId",
    "trace_name": "traceName",
    "session_id": "sessionId",
    "environment": "environment",
    "user_id": "userId",
    "name": "name",
    "type": "type",
    "level": "level",
    "status_message": "statusMessage",
    "start_time": "startTime",
    "end_time": "endTime",
    "updated_at": "updatedAt",
    "created_at": "createdAt",
    "completion_start_time": "completionStartTime",
    "model": "model",
    "version": "version",
    "release": "release",
}
JSON_FIELDS = {
    "metadata_json": "metadata",
    "usage_details_json": "usageDetails",
    "cost_details_json": "costDetails",
    "model_parameters_json": "modelParameters",
    "tags_json": "tags",
}
NUMBER_FIELDS = {
    "latency": "latency",
    "time_to_first_token": "timeToFirstToken",
    "input_cost": "inputCost",
    "output_cost": "outputCost",
    "total_cost": "totalCost",
}
OBSERVATION_COLUMNS: list[tuple[str, arrow.DataType]] = [
    *((name, arrow.string()) for name in TEXT_FIELDS),
    *((name, arrow.large_string()) for name in JSON_FIELDS),
    *((name, arrow.float64()) for name in NUMBER_FIELDS),
    ("is_root", arrow.bool_()),
    ("is_tool", arrow.bool_()),
    ("has_input", arrow.bool_()),
    ("has_output", arrow.bool_()),
    ("input_payload_id", arrow.string()),
    ("output_payload_id", arrow.string()),
    ("source_row", arrow.int64()),
    ("source_sha256", arrow.string()),
    ("bronze_object_key", arrow.string()),
    ("source_fields_json", arrow.large_string()),
]
OBSERVATION_SCHEMA = arrow.schema(OBSERVATION_COLUMNS)
PAYLOAD_COLUMNS: list[tuple[str, arrow.DataType]] = [
    ("payload_id", arrow.string()),
    ("value_type", arrow.string()),
    ("body", arrow.large_string()),
    ("byte_length", arrow.int64()),
]
PAYLOAD_SCHEMA = arrow.schema(PAYLOAD_COLUMNS)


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


def observation_row(record: Record, envelope: Record, bronze_key: str) -> Record:
    """Project facts and payload references while retaining every remaining field.

    :param record: Complete original Langfuse observation.
    :param envelope: Verified source occurrence and checksum.
    :param bronze_key: Exact S3 Parquet key containing this source occurrence.
    :returns: Queryable observation with lossless metadata and bronze provenance.
    """
    metadata = record.get("metadata") or {}
    row: Record = {name: record.get(source) for name, source in TEXT_FIELDS.items()}
    row.update({name: encoded(record.get(source)) for name, source in JSON_FIELDS.items()})
    row.update(
        {
            name: float(record[source]) if record.get(source) is not None else None
            for name, source in NUMBER_FIELDS.items()
        }
    )
    row.update(
        {
            "is_root": record.get("isRootObservation"),
            "is_tool": str(record.get("type", "")).upper() == "TOOL"
            or str(metadata.get("attributes.openinference.span.kind", "")).upper() == "TOOL",
            "source_row": envelope["source_row"],
            "source_sha256": envelope["source_sha256"],
            "bronze_object_key": bronze_key,
            "source_fields_json": encoded(
                {key: value for key, value in record.items() if key not in {"input", "output"}}
            ),
        }
    )
    for role in ("input", "output"):
        row["has_" + role] = role in record
        row[role + "_payload_id"] = fingerprint(record[role]) if role in record else None
    return row
