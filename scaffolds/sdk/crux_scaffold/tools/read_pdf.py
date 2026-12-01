"""Read pdf for the scaffold runtime."""

from __future__ import annotations

from contextlib import closing
from io import BytesIO

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # TODO(AE-389)
from PIL import Image

from crux_scaffold.errors import ToolError
from crux_scaffold.tools.pdf_arguments import PdfArguments
from crux_scaffold.tools.registry import TOOLS
from crux_scaffold.tools.tool import Tool
from crux_scaffold.tools.tool_image import ToolImage
from crux_scaffold.tools.tool_output import ToolOutput
from crux_scaffold.workspace import MAX_OUTPUT_CHARS, RunContext


@TOOLS.register
# docstr-coverage:excused `TODO(AE-392): document ReadPdf.`
class ReadPdf(Tool):
    type_name = "read_pdf"
    description = "Read one PDF page as extracted text and an image, including figures. Reports the page count."
    Arguments = PdfArguments

    # docstr-coverage:excused `TODO(AE-392): document invoke.`
    async def invoke(self, ctx: RunContext, args: PdfArguments) -> ToolOutput:
        content = ctx.workspace.read_bytes(args.path)
        try:
            with pdfium.PdfDocument(content) as document:
                if args.page > len(document):
                    raise ToolError(f"PDF page must be between 1 and {len(document)}")
                with closing(document[args.page - 1]) as page:
                    with closing(page.get_textpage()) as textpage:
                        text = textpage.get_text_bounded()[:MAX_OUTPUT_CHARS]
                    width, height = page.get_size()
                    with (
                        closing(page.render(scale=min(2, 1600 / max(width, height)))) as bitmap,
                        bitmap.to_pil() as image,
                    ):
                        buffer = BytesIO()
                        # Page images accumulate in a conversation and providers cap request size (Google AI
                        # Studio: 20 MB, about 26 RGB pages). A 256-colour palette keeps text sharp and figure
                        # colours, at about a quarter of an RGB PNG's size.
                        image.convert("RGB").quantize(colors=256, method=Image.Quantize.FASTOCTREE).save(
                            buffer, format="PNG", optimize=True
                        )
                    return [f"Page {args.page} of {len(document)}\n{text}", ToolImage(buffer.getvalue())]
        except (pdfium.PdfiumError, ValueError, OSError) as exc:
            if isinstance(exc, ToolError):
                raise
            raise ToolError("cannot read PDF page") from None
