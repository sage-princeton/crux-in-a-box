"""Schema for coding result arguments."""

from __future__ import annotations

from pydantic import Field

from crux_scaffold.tools import Arguments


# docstr-coverage:excused `TODO(AE-392): document CodingResultArguments.`
class CodingResultArguments(Arguments):
    wait: bool = Field(description="Whether to await completion; false returns immediately if still running.")
