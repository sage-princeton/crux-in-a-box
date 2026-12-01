"""Command options for the scaffold runtime."""

from __future__ import annotations

from crux_scaffold.components import Options


# docstr-coverage:excused `TODO(AE-392): document CommandOptions.`
class CommandOptions(Options):
    command: str
    description: str
    timeout_seconds: float = 600
