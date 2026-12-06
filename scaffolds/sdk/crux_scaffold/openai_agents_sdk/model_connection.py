"""Configure models, retries and HTTP clients for SDK inference."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from agents import ModelSettings, OpenAIProvider
from agents.exceptions import ModelBehaviorError
from agents.models.interface import Model
from agents.retry import ModelRetryBackoffSettings, ModelRetrySettings, RetryPolicyContext, retry_policies
from agents.run_config import CallModelData, ModelInputData
from openai import AsyncOpenAI, DefaultAsyncHttpxClient
from openai.types.shared import Reasoning

from crux_scaffold.errors import InvalidDropInError, RequestSizeExceededError
from crux_scaffold.openai_agents_sdk.model_provider import ModelProvider


class ModelConnection:
    """Configure SDK models and own the compatible endpoint's client."""

    def __init__(
        self, model_provider: ModelProvider, env: Mapping[str, str], models: Mapping[str, Model] | None = None
    ) -> None:
        """Keep provider settings and a copy of any per-agent model overrides.

        :param model_provider: Validated provider configuration.
        :param env: Environment supplied for this run.
        :param models: Optional model overrides keyed by agent or model name.
        """
        self.model_provider = model_provider
        self._env = env
        self.models = dict(models or {})
        self.client: AsyncOpenAI | None = None
        self.provider: OpenAIProvider | None = None

    def prepare(self) -> None:
        """Create the configured compatible client once, before constructing SDK agents."""
        if (
            self.model_provider.type == "openai-compatible" or self.model_provider.max_request_bytes is not None
        ) and self.client is None:
            self.client = _validate_and_get_client(self.model_provider, self._env)
            self.provider = OpenAIProvider(
                openai_client=self.client, use_responses=self.model_provider.api == "responses"
            )

    def model(self, agent: str, name: str | None = None) -> str | Model:
        """Resolve a model override or the configured run model for an agent.

        :param agent: Agent or worker handling the request.
        :param name: Configured agent, worker or server name.
        :returns: Resolved SDK model or model identifier.
        """
        key = name or agent
        if key in self.models:
            return self.models[key]
        model = name or self._model_name()
        return self.provider.get_model(model) if self.provider else model

    def settings(self) -> ModelSettings:
        """Build SDK settings for the selected endpoint and reasoning effort.

        :returns: Model settings for the active endpoint.
        """
        return _model_settings(self.model_provider, self._env)

    # docstr-coverage:excused `TODO(AE-392): document select_cache_input.`
    async def select_cache_input(self, data: CallModelData[Any], *, model: str) -> ModelInputData:
        return self.cache_input(data.model_data, model=model)

    def cache_input(self, data: ModelInputData, *, model: str | None = None) -> ModelInputData:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
        """OpenRouter translates these text boundaries to Claude's cache_control blocks.

        Mark stable instructions and retained conversation, never the replaced status tail.
        Normalize text consistently on every request and copy it so markers cannot enter sessions.
        """
        provider = self.model_provider
        if (
            provider.type != "openai-compatible"
            or provider.base_url is None
            or provider.base_url.host != "openrouter.ai"
            or not (model or self._model_name()).removeprefix("~").startswith("anthropic/")
        ):
            return data
        selected = list(data.input)
        if data.instructions:
            selected.insert(0, {"role": "developer", "content": data.instructions})
        candidates = []
        explicit = False
        for index, item in enumerate(selected):
            if not isinstance(item, dict):
                continue
            field = "output" if item.get("type") == "function_call_output" else "content"
            if field == "content" and item.get("role") not in {"user", "developer", "system"}:
                continue
            content = item.get(field)
            if isinstance(content, str):
                content = [{"type": "input_text", "text": content}]
            elif isinstance(content, list):
                content = [dict(part) if isinstance(part, dict) else part for part in content]
            else:
                continue
            explicit |= any(isinstance(part, dict) and "prompt_cache_breakpoint" in part for part in content)
            texts = [
                position
                for position, part in enumerate(content)
                if isinstance(part, dict) and part.get("type") == "input_text" and part.get("text")
            ]
            if not texts:
                continue
            selected[index] = {**item, field: content}  # type: ignore[call-overload]  # TODO(AE-394)
            candidate = (index, field, texts[-1])
            candidates.append(candidate)
        if candidates and not explicit:
            for index, field, position in {candidates[0], candidates[-1]}:
                selected[index][field][position]["prompt_cache_breakpoint"] = {"mode": "explicit"}  # type: ignore[literal-required]  # TODO(AE-394)
        return ModelInputData(input=selected, instructions=None)

    def _model_name(self) -> str:
        """Read the model identifier selected for this run.

        :returns: Configured model identifier.
        :raises InvalidDropInError: If the run configuration cannot satisfy this operation.
        """
        model = self._env.get("CRUX_MODEL")
        if not model:
            raise InvalidDropInError("CRUX_MODEL is not set")
        return model


# docstr-coverage:excused `TODO(AE-392): document _validate_and_get_client.`
def _validate_and_get_client(options: ModelProvider, env: Mapping[str, str]) -> AsyncOpenAI:
    api_key = env.get(options.api_key_env)
    if not api_key:
        raise InvalidDropInError(f"{options.api_key_env} is not set")
    client_options = {}
    if options.max_request_bytes is not None:
        # TODO(AE-316): Look up this limit by provider/model instead of configuring it per drop-in.
        # https://linear.app/agent-evals/issue/AE-316/move-model-specific-configurations-into-configuration-maps-queried-at
        # docstr-coverage:excused `TODO(AE-392): document check_request_size.`
        async def check_request_size(request) -> None:  # type: ignore[no-untyped-def]  # TODO(AE-393)
            size = len(request.content)
            if size > options.max_request_bytes:  # type: ignore[operator]  # TODO(AE-394)
                raise RequestSizeExceededError(size, options.max_request_bytes)  # type: ignore[arg-type]  # TODO(AE-394)

        client_options["http_client"] = DefaultAsyncHttpxClient(event_hooks={"request": [check_request_size]})
    return AsyncOpenAI(api_key=api_key, base_url=str(options.base_url) if options.base_url else None, **client_options)  # type: ignore[arg-type]  # TODO(AE-394)


def _provider_ended_response(context: RetryPolicyContext) -> bool:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
    """A response the provider cut short for its own reasons, such as a content-filter cutoff or a failed status. The
    SDK reports these with one message prefix. Running out of output tokens would only repeat, so it isn't retried."""
    message = str(context.error)
    return (
        isinstance(context.error, ModelBehaviorError)
        and message.startswith("Responses stream ended with terminal event")
        and "max_output_tokens" not in message
    )


# A provider outage, overload or filter cutoff should cost a wait, not the run: an exception here cancels the
# iteration's running coding agents.
TRANSIENT_FAILURES = retry_policies.any(
    retry_policies.provider_suggested(),
    retry_policies.retry_after(),
    retry_policies.network_error(),
    retry_policies.http_status([408, 409, 429, 500, 502, 503, 504]),
    _provider_ended_response,
)
# Retries per model call, backing off from 2s to 60s: about four minutes before a failure ends the iteration.
MODEL_RETRIES = 8


# docstr-coverage:excused `TODO(AE-392): document _model_settings.`
def _model_settings(options: ModelProvider, env: Mapping[str, str]) -> ModelSettings:
    settings = ModelSettings(
        reasoning=Reasoning(effort=env.get("CRUX_REASONING_EFFORT") or None, summary="auto"),  # type: ignore[arg-type]  # TODO(AE-394)
        retry=ModelRetrySettings(
            max_retries=MODEL_RETRIES,
            policy=TRANSIENT_FAILURES,
            backoff=ModelRetryBackoffSettings(initial_delay=2, max_delay=60, multiplier=2, jitter=True),
        ),
    )
    if options.type == "openai-compatible":
        # Compatible endpoints keep state locally; signed reasoning must survive the round trip.
        settings.preserve_raw_usage = True
        settings.extra_body = options.extra_body or None
        if options.api == "responses":
            settings.store = False
            settings.response_include = ["reasoning.encrypted_content"]
        else:
            settings.reasoning = Reasoning(effort=env.get("CRUX_REASONING_EFFORT") or None)  # type: ignore[arg-type]  # TODO(AE-394)
    return settings
