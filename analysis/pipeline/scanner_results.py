"""Validate model findings against the immutable window source map."""

import json
from typing import Any

from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

from .scan_catalog_config import EVENT_SCHEMA

LIMIT = 6
EVENT_FORMAT = "scanner_event_v1"
LEGACY_FORMAT = "scanner_result"


def object_schema(**fields: Any) -> dict[str, Any]:
    """Build a strict object schema.

    :param **fields: Required fields and their schemas.
    :returns: JSON Schema rejecting additional fields.
    """
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


TEXT = {"type": "string"}
CITATION = object_schema(source_id=TEXT, quote=TEXT)
FINDING = object_schema(
    title=TEXT,
    category=TEXT,
    description=TEXT,
    tags={"type": "array", "items": TEXT},
    evidence={"type": "array", "items": CITATION},
)
SCHEMA = object_schema(findings={"type": "array", "items": FINDING})
RESULT_SCHEMAS = {LEGACY_FORMAT: SCHEMA, EVENT_FORMAT: EVENT_SCHEMA}


def resolve_quote(text: bytes, spans: dict[str, dict], citation: dict) -> dict | None:
    """Resolve a unique literal quote to its original payload.

    :param text: Exact rendered window bytes.
    :param spans: Window-local source map indexed by source ID.
    :param citation: Model quote and source ID.
    :returns: Exact original byte bounds and provenance, or no match.
    """
    span = spans.get(citation["source_id"])
    quote = citation["quote"].encode()
    if not span or not quote.strip():
        return None
    visible = text[span["start"] : span["end"]]
    offset = visible.find(quote)
    if offset < 0 or visible.find(quote, offset + 1) >= 0:
        return None
    start = span["source_offset"] + offset
    return {**span, "byte_start": start, "byte_end": start + len(quote), "quote": citation["quote"]}


def validate_response(
    body: dict, text: str, source_map: list[dict], *, result_format: str = LEGACY_FORMAT
) -> tuple[list[dict], bool]:
    """Validate each finding separately.

    :param body: Completion response envelope.
    :param text: Exact rendered log window.
    :param source_map: Provenance spans for the window.
    :param result_format: Response format pinned at planning time.
    :returns: Findings with validation states, and whether the finding cap was reached.
    :raises ValueError: The completion or its output envelope is invalid.
    """
    (choice,) = body["choices"]
    if choice["finish_reason"] != "stop":
        raise ValueError("Model response did not finish")
    result = json.loads(choice["message"]["content"])
    if not isinstance(result, dict) or set(result) != {"findings"} or not isinstance(result["findings"], list):
        raise ValueError("Invalid response envelope")
    spans = {span["source_id"]: span for span in source_map}
    raw = text.encode()
    schema = RESULT_SCHEMAS[result_format]["properties"]["findings"]["items"]
    validator = Draft202012Validator(schema)
    findings = []
    for row in result["findings"]:
        if not validator.is_valid(row) or (
            result_format == EVENT_FORMAT and any(type(row[field]) is not int for field in ("severity", "confidence"))
        ):
            findings.append({"state": "quarantined", "evidence": [], "row": row})
            continue
        citations = [row["index_of_event"]] if result_format == EVENT_FORMAT else row["evidence"]
        evidence = [resolve_quote(raw, spans, citation) for citation in citations]
        valid = bool(evidence) and all(citation is not None for citation in evidence)
        findings.append(
            {
                "state": "validated" if valid else "quarantined",
                "evidence": [item for item in evidence if item is not None],
                "row": row,
            }
        )
    return findings, len(findings) >= LIMIT
