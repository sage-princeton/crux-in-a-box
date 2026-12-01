"""Schema for inbox arguments."""

from __future__ import annotations

from pydantic import Field

from crux_scaffold.tools import Arguments


# docstr-coverage:excused `TODO(AE-392): document InboxArguments.`
class InboxArguments(Arguments):
    wait_seconds: float = Field(0, ge=0, allow_inf_nan=False)
