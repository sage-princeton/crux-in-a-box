"""Validated settings for the concrete SDK runtime."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from crux_scaffold.components import CountLimit, describe
from crux_scaffold.errors import InvalidDropInError
from crux_scaffold.openai_agents_sdk.model_provider import ModelProvider
from crux_scaffold.steering import SteeringOptions

RETIRED_KEYS = frozenset({"interactive_delegates", "background_coding"})


class RuntimeConfig(BaseModel):
    """Configure turns, provider, delegate inbox waits and steering for one SDK runtime."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_turns: CountLimit = 50
    model_provider: ModelProvider = ModelProvider.model_validate({"type": "openai", "api": "responses"})
    coding_result_wait_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)] | Literal["unlimited"] = 1800
    steering: SteeringOptions | None = None

    @classmethod
    def from_config(cls, table: Mapping[str, Any]) -> Self:
        """Validate the runtime table before constructing agents or making a probe.

        :param table: Raw settings from the drop-in.
        :returns: Validated SDK configuration.
        :raises InvalidDropInError: If the table contains unsupported settings.
        """
        for key in RETIRED_KEYS & table.keys():
            raise InvalidDropInError(
                f"runtime.{key} was removed: delegates always start in the background with a durable "
                "conversation per task. Delete the setting."
            )
        try:
            return cls.model_validate(table)
        except ValidationError as exc:
            raise InvalidDropInError(f"runtime: {describe(exc)}") from None
