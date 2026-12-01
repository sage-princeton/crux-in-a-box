"""Schema for rest arguments."""

from __future__ import annotations

from pydantic import Field

from crux_scaffold.tools.arguments import Arguments


# docstr-coverage:excused `TODO(AE-392): document RestArguments.`
class RestArguments(Arguments):
    seconds: int = Field(description="How long you would like to wait.")
    reason: str = Field(description="What you are waiting for.")
