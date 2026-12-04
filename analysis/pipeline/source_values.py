"""Preserve JSON value identity while preparing dbt's relational dimensions."""

import json
from collections.abc import Iterator
from typing import Any

import pyarrow as arrow

from .records import Record, encoded, fingerprint
from .silver_rows import payload_row

PAYLOAD_TYPE = arrow.struct(
    [
        ("value_row_key", arrow.string()),
        ("payload_id", arrow.string()),
        ("value_type", arrow.string()),
        ("body", arrow.large_string()),
        ("byte_length", arrow.int64()),
    ]
)
TOOL_TYPE = arrow.struct(
    [
        ("tool_id", arrow.string()),
        ("tool_name", arrow.string()),
        ("description", arrow.large_string()),
        ("parameters_json", arrow.large_string()),
        ("options_json", arrow.large_string()),
    ]
)
TAG_TYPE = arrow.struct(
    [
        ("tag_id", arrow.string()),
        ("namespace", arrow.string()),
        ("name", arrow.string()),
        ("value_type", arrow.string()),
        ("value_json", arrow.large_string()),
        ("entity_type", arrow.string()),
        ("entity_id", arrow.string()),
        ("origin", arrow.string()),
    ]
)
VALUE_COLUMNS: list[tuple[str, arrow.DataType]] = [
    ("project_id", arrow.string()),
    ("observation_id", arrow.string()),
    ("facts_json", arrow.large_string()),
    ("has_input", arrow.bool_()),
    ("has_output", arrow.bool_()),
    ("input_payload_id", arrow.string()),
    ("output_payload_id", arrow.string()),
    ("configuration_payload_id", arrow.string()),
    ("invocation_configuration_payload_id", arrow.string()),
    ("pricing_payload_id", arrow.string()),
    ("tool_id", arrow.string()),
    ("is_tool", arrow.bool_()),
    ("payloads", arrow.list_(PAYLOAD_TYPE)),
    ("tools", arrow.list_(TOOL_TYPE)),
    ("tags", arrow.list_(TAG_TYPE)),
]
VALUE_SCHEMA = arrow.schema(VALUE_COLUMNS)


def structured(value: Any) -> Any:
    """Decode a declared JSON configuration field when its representation permits.

    :param value: Configuration or schema value; never an IO payload.
    :returns: Decoded structured configuration or the unchanged opaque value.
    """
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def tool_definition(definition: Record, project_id: str) -> Record:
    """Build a versioned identity for a complete or partial tool definition.

    :param definition: Tool name, description, schema, and optional provider fields.
    :param project_id: Project identity for the catalog namespace.
    :returns: Stable tool identity plus its owned attributes.
    """
    inner = definition.get("function", definition)
    if not isinstance(inner, dict):
        inner = {"name": str(inner)}
    name = inner.get("name") or definition.get("type") or "unknown"
    schema = structured(inner.get("parameters"))
    options = {key: value for key, value in inner.items() if key not in {"name", "description", "parameters"}}
    if "function" in definition:
        options.update({key: value for key, value in definition.items() if key != "function"})
    identity = [project_id, name, inner.get("description"), schema, options]
    return {
        "tool_id": fingerprint(identity),
        "tool_name": name,
        "description": inner.get("description"),
        "parameters_json": encoded(schema),
        "options_json": encoded(options),
    }


def add_payload(row: Record, role: str, value: Any) -> str:
    """Append a typed value to this observation's dbt staging output.

    :param row: Mutable observation value bundle.
    :param role: Unique source-value role within this observation.
    :param value: Original IO or normalized configuration value.
    :returns: Content-addressed payload ID.
    """
    payload = payload_row(value)
    payload["value_row_key"] = fingerprint([row["project_id"], row["observation_id"], role])
    row["payloads"].append(payload)
    return str(payload["payload_id"])


def configuration(row: Record, role: str, value: Any) -> str | None:
    """Separate declared tool definitions from a request configuration.

    :param row: Mutable value bundle receiving definitions and payloads.
    :param role: Configuration source field.
    :param value: Declared configuration value.
    :returns: Configuration payload ID, or null when no configuration exists.
    """
    if value is None:
        return None
    value = structured(value)
    if isinstance(value, dict) and isinstance(value.get("tools"), list):
        tools = [tool_definition(tool, row["project_id"]) for tool in value["tools"] if isinstance(tool, dict)]
        if len(tools) == len(value["tools"]):
            row["tools"].extend(tools)
            value = {key: item for key, item in value.items() if key != "tools"}
            value["tool_ids"] = [tool["tool_id"] for tool in tools]
    return add_payload(row, role, value)


def add_tag(row: Record, name: str, value: Any, entity_type: str, entity_id: str, origin: str) -> None:
    """Append a source-scoped tag assignment with a shared typed value identity.

    :param row: Mutable observation value bundle.
    :param name: Source tag or metadata key.
    :param value: Typed tag value.
    :param entity_type: Trace or observation subject.
    :param entity_id: Original subject identifier.
    :param origin: Source field identifying the assignment's meaning.
    """
    namespace = "langfuse" if origin == "tags" else "metadata"
    row["tags"].append(
        {
            "tag_id": fingerprint([namespace, name, value]),
            "namespace": namespace,
            "name": name,
            "value_type": type(value).__name__,
            "value_json": encoded(value),
            "entity_type": entity_type,
            "entity_id": entity_id,
            "origin": origin,
        }
    )


def source_values(record: Record) -> Record:
    """Extract lossless values, tool definitions, and properly scoped source tags.

    :param record: Original observation selected by dbt's revision model.
    :returns: One typed bundle consumed by final SQL models.
    """
    metadata = record.get("metadata") or {}
    is_tool = (
        str(record.get("type", "")).upper() == "TOOL" or metadata.get("attributes.openinference.span.kind") == "TOOL"
    )
    row: Record = {
        "project_id": record["projectId"],
        "observation_id": record["id"],
        "payloads": [],
        "tools": [],
        "tags": [],
        "is_tool": is_tool,
        "tool_id": None,
    }
    row["facts_json"] = encoded(
        {
            key: value
            for key, value in record.items()
            if key not in {"input", "output", "metadata", "modelParameters", "tags"}
        }
    )
    for role in ("input", "output"):
        row["has_" + role] = role in record
        row[role + "_payload_id"] = add_payload(row, role, record[role]) if role in record else None
    row["configuration_payload_id"] = configuration(row, "modelParameters", record.get("modelParameters"))
    row["invocation_configuration_payload_id"] = configuration(
        row, "invocation", metadata.get("attributes.llm.invocation_parameters")
    )
    prices = {
        key: record.get(key)
        for key in ("inputPrice", "outputPrice", "totalPrice", "usagePricingTierId", "usagePricingTierName")
    }
    row["pricing_payload_id"] = (
        add_payload(row, "pricing", prices) if any(value is not None for value in prices.values()) else None
    )
    promoted = {"attributes.llm.invocation_parameters"}
    if is_tool:
        definition = tool_definition(
            {
                "name": metadata.get("attributes.tool.name") or record.get("name"),
                "description": metadata.get("attributes.tool.description"),
                "parameters": metadata.get("attributes.tool.parameters"),
            },
            row["project_id"],
        )
        row["tools"].append(definition)
        row["tool_id"] = definition["tool_id"]
        promoted.update({"attributes.tool.name", "attributes.tool.description", "attributes.tool.parameters"})
    aliases = {
        "attributes.langfuse.trace.name": record.get("traceName"),
        "attributes.langfuse.trace.tags": record.get("tags"),
        "attributes.llm.model_name": record.get("model"),
        "attributes.session.id": record.get("sessionId"),
        "attributes.user.id": record.get("userId"),
        "resourceAttributes.langfuse.environment": record.get("environment"),
    }
    for key, value in metadata.items():
        if key in promoted or (key in aliases and (value == aliases[key] or structured(value) == aliases[key])):
            continue
        add_tag(row, key, value, "observation", record["id"], "metadata")
    for value in record.get("tags") or []:
        subject = record.get("traceId")
        add_tag(row, "tag", value, "trace" if subject else "observation", subject or record["id"], "tags")
    return row


def value_batches(reader: arrow.RecordBatchReader) -> Iterator[arrow.RecordBatch]:
    """Project source batches without accumulating the complete dataset.

    :param reader: Adapter-provided original observation batches.
    :yields: Bounded Arrow value bundles for dbt materialization.
    """
    for batch in reader:
        values = [source_values(json.loads(row["source_json"])) for row in batch.to_pylist()]
        yield arrow.RecordBatch.from_pylist(values, schema=VALUE_SCHEMA)
