"""Schema for pdf arguments."""

from __future__ import annotations

from pydantic import Field

from crux_scaffold.tools.path_arguments import PathArguments


# docstr-coverage:excused `TODO(AE-392): document PdfArguments.`
class PdfArguments(PathArguments):
    page: int = Field(ge=1, description="The PDF page to extract and render, starting at 1.")
