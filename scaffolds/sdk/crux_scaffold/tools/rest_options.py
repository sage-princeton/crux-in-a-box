"""Rest options for the scaffold runtime."""

from __future__ import annotations

from pydantic import Field

from crux_scaffold.components import Options


# docstr-coverage:excused `TODO(AE-392): document RestOptions.`
class RestOptions(Options):
    min_seconds: float = Field(10, gt=0)
    max_seconds: float = Field(300, gt=0)
    total_seconds: float = Field(3600, ge=0)
