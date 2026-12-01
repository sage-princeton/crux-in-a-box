"""Shell options for the scaffold runtime."""

from __future__ import annotations

from crux_scaffold.components import Options


# docstr-coverage:excused `TODO(AE-392): document ShellOptions.`
class ShellOptions(Options):
    timeout_seconds: float = 600
