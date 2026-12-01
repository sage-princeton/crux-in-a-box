"""What a Turn is exported as: the Observation schema and its OTLP serialization.

A turn becomes, in the order each piece is complete:

  "<Agent> Turn started"  event       the prompt, as soon as it is written
  "LLM"                   generation  one per model response: text, tool calls, usage
  <tool name>             tool        one per tool call, once it has an output
  <record name>           span        anything else the agent recorded, e.g. a command
                                      code mode's exec ran, with its own timing
  <unrecognized kind>     event       a line the source could not interpret, kept whole;
                                      the root lists these kinds in `unrecognized_types`
  "<Agent> Turn"          agent       the root, with input and output, once the turn ends

Subagent turns use "<Agent> Subagent Turn" and "LLM Subagent". Every observation
but a main-thread root is a child of its turn's root; a subagent's root is a child
of the root of the turn that spawned it. Langfuse reads the trace's name, session,
user, environment, tags and metadata from each span, so every span carries them.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum

from live_trace.model import Record, Thread, ToolCall, Turn, TurnEnd, Usage


# docstr-coverage:excused `TODO(AE-400): document hexid.`
def hexid(*parts: object, n: int = 16) -> str:
    return hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()[:n]


class TurnIds:
    """Observation ids for one turn, a function of its thread and turn so every pass agrees on them."""

    # docstr-coverage:excused `TODO(AE-400): document __init__.`
    def __init__(self, thread_id: str, turn_id: str):  # noqa: DOC101, DOC103  # TODO(AE-400)
        self.thread_id, self.turn_id = thread_id, turn_id

    # docstr-coverage:excused `TODO(AE-400): document trace.`
    def trace(self) -> str:
        return hexid(self.thread_id, self.turn_id, "trace", n=32)

    # docstr-coverage:excused `TODO(AE-400): document root.`
    def root(self) -> str:
        return hexid(self.thread_id, self.turn_id, "root")

    # docstr-coverage:excused `TODO(AE-400): document started.`
    def started(self) -> str:
        return hexid(self.thread_id, self.turn_id, "started")

    # docstr-coverage:excused `TODO(AE-400): document step.`
    def step(self, index: int) -> str:
        return hexid(self.thread_id, self.turn_id, "step", index)

    # docstr-coverage:excused `TODO(AE-400): document tool.`
    def tool(self, call_id: str) -> str:
        return hexid(self.thread_id, self.turn_id, "tool", call_id)

    # docstr-coverage:excused `TODO(AE-400): document record.`
    def record(self, index: int) -> str:
        return hexid(self.thread_id, self.turn_id, "record", index)


@dataclass(frozen=True)
class TraceContext:
    """The trace-level attributes every span carries."""

    environment: str
    session_id: str
    name: str
    user_id: str | None = None
    tags: tuple[str, ...] = ()
    metadata: tuple[tuple[str, str], ...] = ()

    # docstr-coverage:excused `TODO(AE-400): document attributes.`
    def attributes(self) -> dict[str, object]:
        attrs: dict[str, object] = {
            "langfuse.environment": self.environment,
            "langfuse.session.id": self.session_id,
            "langfuse.trace.name": self.name,
            "langfuse.trace.tags": list(self.tags),
        }
        if self.user_id:
            attrs["langfuse.user.id"] = self.user_id
        attrs.update({f"langfuse.trace.metadata.{k}": v for k, v in self.metadata})
        return attrs


@dataclass(frozen=True)
class Placement:
    """Where a turn's observations go: its trace, and the span its root hangs under (None for a main turn)."""

    trace_id: str
    parent_span_id: str | None


# docstr-coverage:excused `TODO(AE-400): document Kind.`
class Kind(Enum):
    EVENT = "event"
    GENERATION = "generation"
    TOOL = "tool"
    SPAN = "span"
    AGENT = "agent"


@dataclass(frozen=True)
class Observation:
    """One Langfuse observation, sent once as one OTLP span."""

    span_id: str
    parent_id: str | None
    name: str
    kind: Kind
    start: float
    end: float
    input: object = None
    output: object = None
    model: str | None = None
    usage: Usage | None = None
    level: str | None = None
    status_message: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)
    #: Set on events for lines the source could not interpret; not sent, only counted and logged.
    unrecognized_kind: str | None = None

    # docstr-coverage:excused `TODO(AE-400): document attributes.`
    def attributes(self) -> dict[str, object]:
        attrs: dict[str, object] = {"langfuse.observation.type": self.kind.value}
        optional = {
            "langfuse.observation.input": self.input,
            "langfuse.observation.output": self.output,
            "langfuse.observation.model.name": self.model,
            "langfuse.observation.level": self.level,
            "langfuse.observation.status_message": self.status_message,
        }
        attrs.update({k: v for k, v in optional.items() if v is not None})
        if self.usage is not None:
            counts = {
                "input": self.usage.input,
                "output": self.usage.output,
                "input_cached_tokens": self.usage.cached_input,
                "output_reasoning_tokens": self.usage.reasoning_output,
            }
            attrs["langfuse.observation.usage_details"] = {k: v for k, v in counts.items() if isinstance(v, int)}
        attrs.update({f"langfuse.observation.metadata.{k}": v for k, v in self.metadata.items()})
        return attrs

    # docstr-coverage:excused `TODO(AE-400): document to_otlp.`
    def to_otlp(self, trace_id: str, trace: TraceContext) -> dict:
        span = {
            "traceId": trace_id,
            "spanId": self.span_id,
            "name": self.name,
            "kind": 1,
            "status": {},
            "startTimeUnixNano": str(int(self.start * 1e9)),
            "endTimeUnixNano": str(int(self.end * 1e9)),
            "attributes": [_otlp_attribute(k, v) for k, v in {**trace.attributes(), **self.attributes()}.items()],
        }
        if self.parent_id:
            span["parentSpanId"] = self.parent_id
        return span


# docstr-coverage:excused `TODO(AE-400): document _otlp_attribute.`
def _otlp_attribute(key: str, value: object) -> dict:
    match value:
        case list() if all(isinstance(v, str) for v in value):
            return {"key": key, "value": {"arrayValue": {"values": [{"stringValue": v} for v in value]}}}
        case str():
            return {"key": key, "value": {"stringValue": value}}
        case _:
            return {"key": key, "value": {"stringValue": json.dumps(value)}}


def observations_for(  # noqa: DOC101, DOC103, DOC201  # TODO(AE-400)
    agent: str, thread: Thread, turn: Turn, placement: Placement, finalize: bool = False
) -> list[Observation]:
    """Every observation of `turn` that is complete now, in a stable order.

    finalize ends a turn that is still open, as STOPPED: its agent has exited, so
    nothing more will be written. Ending a turn also completes its open model
    response and any tool call still waiting for output (flagged as a warning).
    """
    ids = TurnIds(thread.thread_id, turn.turn_id)
    prefix = agent.lower()
    names = _Names(agent, thread.is_subagent)
    end, ended = turn.end, turn.ended
    if end is None and finalize:
        end, ended = TurnEnd.STOPPED, turn.last_activity

    # docstr-coverage:excused `TODO(AE-400): document meta.`
    def meta(**extra: str) -> dict[str, str]:
        return {
            f"{prefix}.thread_id": thread.thread_id,
            f"{prefix}.turn_id": turn.turn_id,
            **{f"{prefix}.{k}": v for k, v in extra.items()},
        }

    out: list[Observation] = []
    if turn.prompt is not None:
        out.append(
            Observation(
                ids.started(),
                ids.root(),
                names.started,
                Kind.EVENT,
                turn.prompt_at,  # type: ignore[arg-type]  # TODO(AE-402)
                turn.prompt_at,  # type: ignore[arg-type]  # TODO(AE-402)
                input=turn.prompt,
                metadata=meta(),
            )
        )
    for step in turn.steps:
        if not step.complete and end is None:
            continue
        output: dict[str, object] = {"role": "assistant", "content": "\n".join(step.text)}
        if step.reasoning_summary:
            output["reasoning_summary"] = "\n".join(step.reasoning_summary)
        if step.calls:
            output["tool_calls"] = [{"name": c.name, "arguments": c.arguments} for c in step.calls]
        out.append(
            Observation(
                ids.step(step.index),
                ids.root(),
                names.generation,
                Kind.GENERATION,
                step.started,
                step.ended,
                output=output,
                model=turn.model,
                usage=step.usage,
                metadata=meta(step_index=str(step.index)),
            )
        )
    for call in turn.tool_calls.values():
        if not call.complete and end is None:
            continue
        out.append(_tool(call, ids, ended, meta(call_id=call.call_id, **_namespace(call))))
    out += [_record(record, ids.record(n), ids.root(), meta()) for n, record in enumerate(turn.records)]
    if end is not None:
        root_meta = meta(ended_by=end.value, tool_call_count=str(len(turn.tool_calls)))
        if turn.unrecognized:
            root_meta[f"{prefix}.unrecognized_types"] = ",".join(turn.unrecognized)
        out.append(
            Observation(
                ids.root(),
                placement.parent_span_id,
                names.turn,
                Kind.AGENT,
                turn.started,
                ended,  # type: ignore[arg-type]  # TODO(AE-402)
                input=turn.prompt or "",
                output=turn.output,
                level="WARNING" if end.warning(agent) else None,
                status_message=end.warning(agent),
                metadata=root_meta,
            )
        )
    return out


# docstr-coverage:excused `TODO(AE-400): document _record.`
def _record(record: Record, span_id: str, root_id: str, metadata: dict[str, str]) -> Observation:
    if record.unrecognized:
        return Observation(
            span_id,
            root_id,
            record.name,
            Kind.EVENT,
            record.started,
            record.started,
            input=record.input,
            metadata=metadata,
            unrecognized_kind=record.name,
        )
    return Observation(
        span_id,
        root_id,
        record.name,
        Kind.SPAN,
        record.started,
        record.ended,
        input=record.input,
        output=record.output,
        level="WARNING" if record.failed else None,
        metadata=metadata,
    )


# docstr-coverage:excused `TODO(AE-400): document _tool.`
def _tool(call: ToolCall, ids: TurnIds, turn_ended: float | None, metadata: dict[str, str]) -> Observation:
    output = call.output if call.output is None or isinstance(call.output, str) else json.dumps(call.output)
    if call.complete:
        return Observation(
            ids.tool(call.call_id),
            ids.root(),
            call.name,
            Kind.TOOL,
            call.started,
            call.finished,  # type: ignore[arg-type]  # TODO(AE-402)
            input=call.arguments,
            output=output,
            metadata=metadata,
        )
    return Observation(
        ids.tool(call.call_id),
        ids.root(),
        call.name,
        Kind.TOOL,
        call.started,
        turn_ended,  # type: ignore[arg-type]  # TODO(AE-402)
        input=call.arguments,
        level="WARNING",
        status_message="The turn ended before this call wrote an output",
        metadata=metadata,
    )


# docstr-coverage:excused `TODO(AE-400): document _namespace.`
def _namespace(call: ToolCall) -> dict[str, str]:
    return {"namespace": call.namespace} if call.namespace else {}


@dataclass(frozen=True)
# docstr-coverage:excused `TODO(AE-400): document _Names.`
class _Names:
    agent: str
    subagent: bool

    @property
    # docstr-coverage:excused `TODO(AE-400): document turn.`
    def turn(self) -> str:
        return f"{self.agent} Subagent Turn" if self.subagent else f"{self.agent} Turn"

    @property
    # docstr-coverage:excused `TODO(AE-400): document started.`
    def started(self) -> str:
        return f"{self.turn} started"

    @property
    # docstr-coverage:excused `TODO(AE-400): document generation.`
    def generation(self) -> str:
        return "LLM Subagent" if self.subagent else "LLM"
