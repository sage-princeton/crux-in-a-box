"""Schema for write arguments."""

from __future__ import annotations

from pydantic import Field

from crux_scaffold.tools.path_arguments import PathArguments


# docstr-coverage:excused `TODO(AE-392): document WriteArguments.`
class WriteArguments(PathArguments):
    content: str = Field(description="The complete new file content.")
