"""Observability behind one interface, so the backend (Langfuse today) can be swapped without touching the loop."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

from langfuse import Langfuse, propagate_attributes
from opentelemetry.sdk.trace.export import SpanExporter

from crux_scaffold.usage import TokenUsage

PLATFORM = "openai-agents"
DEFAULT_LANGFUSE_URL = "https://us.cloud.langfuse.com"
RecordKind = Literal["span", "tool", "evaluator", "agent"]


@dataclass(frozen=True)
class RunIdentity:
    """Who a run is. Keys match the Codex/Claude boxes' trace metadata so runs compare across scaffolds."""

    run_slug: str
    workspace_id: str
    model: str
    effort: str

    @classmethod
    # docstr-coverage:excused `TODO(AE-392): document from_env.`
    def from_env(cls, env: Mapping[str, str]) -> RunIdentity:
        return cls(
            run_slug=env.get("RUN_SLUG") or "local",
            workspace_id=env.get("CRUX_WORKSPACE_ID", ""),
            model=env.get("CRUX_MODEL", ""),
            effort=env.get("CRUX_REASONING_EFFORT", ""),
        )

    @property
    # docstr-coverage:excused `TODO(AE-392): document environment.`
    def environment(self) -> str:
        return self.run_slug.lower()

    # docstr-coverage:excused `TODO(AE-392): document metadata.`
    def metadata(self) -> dict[str, str]:
        return {
            "workspaceId": self.workspace_id,
            "runSlug": self.run_slug,
            "agentPlatform": PLATFORM,
            "configuredModel": self.model,
            "configuredEffort": self.effort,
        }

    # docstr-coverage:excused `TODO(AE-392): document tags.`
    def tags(self) -> list[str]:
        tags = [f"run:{self.run_slug}", f"platform:{PLATFORM}"]
        return [f"workspace:{self.workspace_id}", *tags] if self.workspace_id else tags


@dataclass
class GenerationOutcome:
    """What a generation produced, set by the caller before the generation ends."""

    output: Any = None
    usage: TokenUsage | None = None


# TODO(AE-247): standardize and version the Langfuse export schema.
class Telemetry(ABC):
    """Langfuse v4 never updates an observation it has stored, so each one is sent once, when it ends. Short
    observations under short traces keep a run visible while it progresses; an observation still open when the
    scaffold is stopped is sent marked as stopped (AE-240)."""

    #: Whether the agent runtime should export its own SDK spans into this backend.
    sdk_tracing: bool = False

    @abstractmethod
    @contextmanager
    def trace(self, name: str, metadata: Mapping[str, Any] | None = None) -> Iterator[None]:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
        """A new trace, in the run's session. Observations made inside it nest under it."""

    @abstractmethod
    def record(self, name: str, kind: RecordKind, input: Any, output: Any) -> None:  # noqa: DOC101, DOC103  # TODO(AE-392)
        """A finished observation, sent now."""

    @abstractmethod
    @contextmanager
    def generation(self, name: str, model: str | None, input: Any) -> Iterator[GenerationOutcome]:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
        """A long model call, such as a coding-agent turn. Observations recorded inside it nest under it."""

    # docstr-coverage:excused `TODO(AE-392): document flush.`
    def flush(self) -> None:
        return None


# docstr-coverage:excused `TODO(AE-392): document NullTelemetry.`
class NullTelemetry(Telemetry):
    @contextmanager
    # docstr-coverage:excused `TODO(AE-392): document trace.`
    def trace(self, name: str, metadata: Mapping[str, Any] | None = None) -> Iterator[None]:
        yield

    # docstr-coverage:excused `TODO(AE-392): document record.`
    def record(self, name: str, kind: RecordKind, input: Any, output: Any) -> None:
        return None

    @contextmanager
    # docstr-coverage:excused `TODO(AE-392): document generation.`
    def generation(self, name: str, model: str | None, input: Any) -> Iterator[GenerationOutcome]:
        yield GenerationOutcome()


STOPPED = "stopped: the scaffold was stopped before this finished"


# docstr-coverage:excused `TODO(AE-392): document LangfuseTelemetry.`
class LangfuseTelemetry(Telemetry):
    sdk_tracing = True

    # docstr-coverage:excused `TODO(AE-392): document __init__.`
    def __init__(self, client: Langfuse, identity: RunIdentity) -> None:
        self.client = client
        self.identity = identity

    @contextmanager
    # docstr-coverage:excused `TODO(AE-392): document observe.`
    def observe(self, **kwargs: Any) -> Iterator[Any]:
        with self.client.start_as_current_observation(**kwargs) as observation:
            try:
                yield observation
            except (asyncio.CancelledError, KeyboardInterrupt):
                observation.update(level="WARNING", status_message=STOPPED)
                raise

    @contextmanager
    # docstr-coverage:excused `TODO(AE-392): document trace.`
    def trace(self, name: str, metadata: Mapping[str, Any] | None = None) -> Iterator[None]:
        with (
            self.observe(as_type="span", name=name, metadata=metadata),
            propagate_attributes(
                session_id=self.identity.run_slug,
                user_id=self.identity.run_slug,
                tags=self.identity.tags(),
                metadata=self.identity.metadata(),
                trace_name=name,
            ),
        ):
            yield

    # docstr-coverage:excused `TODO(AE-392): document record.`
    def record(self, name: str, kind: RecordKind, input: Any, output: Any) -> None:
        with self.client.start_as_current_observation(as_type=kind, name=name, input=input, output=output):
            pass

    @contextmanager
    # docstr-coverage:excused `TODO(AE-392): document generation.`
    def generation(self, name: str, model: str | None, input: Any) -> Iterator[GenerationOutcome]:
        outcome = GenerationOutcome()
        with self.observe(as_type="generation", name=name, model=model, input=input) as observation:
            try:
                yield outcome
            finally:
                observation.update(output=outcome.output, usage_details=outcome.usage and usage_details(outcome.usage))

    # docstr-coverage:excused `TODO(AE-392): document flush.`
    def flush(self) -> None:
        self.client.flush()


def usage_details(usage: TokenUsage) -> dict[str, int]:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
    """Langfuse's exclusive usage buckets: each token counted once, so each is priced once and at its own rate."""
    details = {
        "input": usage.input_tokens - usage.cached_input_tokens - usage.cache_write_input_tokens,
        "input_cached_tokens": usage.cached_input_tokens,
        "input_cache_creation": usage.cache_write_input_tokens,
        "output": usage.output_tokens - usage.reasoning_output_tokens,
        "output_reasoning_tokens": usage.reasoning_output_tokens,
    }
    return {key: count for key, count in details.items() if count or key in ("input", "output")}


# docstr-coverage:excused `TODO(AE-392): document telemetry_from_env.`
def telemetry_from_env(
    env: Mapping[str, str], identity: RunIdentity, span_exporter: SpanExporter | None = None
) -> Telemetry:
    public_key, secret_key = env.get("LANGFUSE_PUBLIC_KEY"), env.get("LANGFUSE_SECRET_KEY")
    if not (public_key and secret_key):
        return NullTelemetry()
    client = Langfuse(
        public_key=public_key,
        secret_key=secret_key,
        base_url=env.get("LANGFUSE_BASE_URL") or DEFAULT_LANGFUSE_URL,
        environment=identity.environment,
        span_exporter=span_exporter,
    )
    return LangfuseTelemetry(client, identity)
