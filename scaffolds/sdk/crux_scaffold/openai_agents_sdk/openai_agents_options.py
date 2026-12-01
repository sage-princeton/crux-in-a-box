"""Openai agents options for the scaffold runtime."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from crux_scaffold.components import CountLimit, Options
from crux_scaffold.openai_agents_sdk.model_provider_options import ModelProviderOptions
from crux_scaffold.steering import SteeringOptions


# docstr-coverage:excused `TODO(AE-392): document OpenAIAgentsOptions.`
class OpenAIAgentsOptions(Options):
    max_turns: CountLimit = 50
    model_provider: ModelProviderOptions = ModelProviderOptions(type="openai", api="responses")  # type: ignore[call-arg]  # TODO(AE-394)
    background_coding: bool = False
    # TODO(AE-326): Make interactive delegates the only mode and remove the opt-in flag.
    interactive_delegates: bool = False
    coding_result_wait_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)] | Literal["unlimited"] = 1800
    steering: SteeringOptions | None = None
