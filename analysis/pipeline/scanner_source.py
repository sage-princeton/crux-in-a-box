"""Render a local Silver snapshot into deterministic windows with byte-level citations."""

import hashlib
import json
from array import array
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TypedDict

import duckdb
import tiktoken

ENCODING = "o200k_base"
WINDOW_TOKENS = 250_000
OVERLAP_TOKENS = 25_000

_OBSERVATIONS = """
    SELECT o.project_id, o.observation_id, o.trace_id, o.parent_observation_id,
           o.session_id, o.environment, o.name, o.type, epoch_us(o.start_time),
           o.input_payload_id, i.body, o.output_payload_id, u.body
    FROM int_observations o
    LEFT JOIN int_payloads i ON i.payload_id = o.input_payload_id
    LEFT JOIN int_payloads u ON u.payload_id = o.output_payload_id
    ORDER BY o.start_time ASC NULLS LAST, o.project_id, o.observation_id
"""
_CONTEXT_FIELDS = (
    "project_id",
    "observation_id",
    "trace_id",
    "parent_observation_id",
    "session_id",
    "environment",
    "name",
    "type",
    "start_time",
)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class SourceSpan(TypedDict):
    """Map a half-open range of window bytes to a verbatim Silver payload slice."""

    source_id: str
    start: int
    end: int
    source_offset: int
    project_id: str
    observation_id: str
    payload_id: str
    field: str
    source_sha256: str


@dataclass(frozen=True)
class Chunk:
    """Hold one window and its half-open logical token bounds, with a zero-based ordinal."""

    ordinal: int
    token_start: int
    token_end: int
    text: str
    spans: list[SourceSpan]


def file_digest(path: Path) -> str:
    """Hash a local file without loading it into memory.

    :param path: File to hash.
    :returns: Hexadecimal digest.
    """
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _json(value: object) -> str:
    """Serialize context on one line.

    :param value: Context or identifiers to serialize.
    :returns: Stable JSON text.
    """
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), default=str)


def _render(row: tuple, start: int) -> tuple[bytes, list[SourceSpan]]:
    """Render an observation with verbatim payload bytes.

    :param row: Observation and its joined payloads.
    :param start: Absolute byte position in the rendered stream.
    :returns: Rendered bytes and absolute spans.
    :raises ValueError: A referenced payload is missing.
    """
    context = dict(zip(_CONTEXT_FIELDS, row[:9], strict=True))
    if row[8] is not None:
        context["start_time"] = (_EPOCH + timedelta(microseconds=row[8])).isoformat()
    rendered = bytearray(f"[[observation {_json(context)}]]\n".encode())
    spans: list[SourceSpan] = []
    for field, (payload_id, body) in zip(("input", "output"), (row[9:11], row[11:13]), strict=True):
        if payload_id is None:
            continue
        if body is None:
            raise ValueError("Silver observation references a missing payload")
        source_id = hashlib.sha256(_json((row[0], row[1], field, payload_id)).encode()).hexdigest()
        rendered.extend(f"[[{field} source_id={source_id}]]\n".encode())
        raw = body.encode("utf-8")
        if raw:
            spans.append(
                SourceSpan(
                    source_id=source_id,
                    start=start + len(rendered),
                    end=start + len(rendered) + len(raw),
                    source_offset=0,
                    project_id=row[0],
                    observation_id=row[1],
                    payload_id=payload_id,
                    field=field,
                    source_sha256=hashlib.sha256(raw).hexdigest(),
                )
            )
        rendered.extend(raw)
        rendered.extend(b"\n")
    return bytes(rendered), spans


class _WindowBuffer:
    """Keep the remaining token boundaries, rendered bytes, and absolute source spans."""

    def __init__(self, encoding: tiktoken.Encoding) -> None:
        """Initialize an empty stream at offset zero.

        :param encoding: Tokenizer for the stream.
        """
        self.encoding = encoding
        self.bytes = bytearray()
        self.offsets = array("Q", [0])
        self.spans: deque[SourceSpan] = deque()
        self.byte_start = self.token_start = self.ordinal = 0

    @property
    def token_count(self) -> int:
        """Return the number of logical tokens currently in the buffer."""
        return len(self.offsets) - 1

    def append(self, row: tuple) -> None:
        """Append a rendered observation and its source spans.

        :param row: Observation and payloads to render and tokenize.
        """
        rendered, spans = _render(row, self.offsets[-1])
        offset = self.offsets[-1]
        # In o200k_base no regex piece crosses the record delimiter ("\n[[").
        # Encoding records independently therefore equals encoding the whole stream once.
        for token in self.encoding.encode_ordinary(rendered.decode("utf-8")):
            offset += len(self.encoding.decode_single_token_bytes(token))
            self.offsets.append(offset)
        self.bytes.extend(rendered)
        self.spans.extend(spans)

    def window(self, size: int) -> Chunk:
        """Read a window and clip incomplete edge code points.

        :param size: Number of logical tokens to read.
        :returns: Visible window and provenance.
        """
        start = 0
        end = self.offsets[size] - self.byte_start
        while start < end and self.bytes[start] & 0xC0 == 0x80:
            start += 1
        while end > start and end < len(self.bytes) and self.bytes[end] & 0xC0 == 0x80:
            end -= 1
        text = self.bytes[start:end].decode("utf-8")
        spans = list(self._clip_spans(self.byte_start + start, self.byte_start + end))
        return Chunk(self.ordinal, self.token_start, self.token_start + size, text, spans)

    def _clip_spans(self, start: int, end: int) -> Iterator[SourceSpan]:
        """Clip payload spans to the visible portion of the window.

        :param start: First visible stream byte.
        :param end: Exclusive visible stream byte bound.
        :yields: Clipped spans with window-local offsets.
        """
        for span in self.spans:
            if span["start"] >= end:
                break
            clipped_start = max(start, span["start"])
            clipped_end = min(end, span["end"])
            if clipped_start < clipped_end:
                yield {
                    **span,
                    "start": clipped_start - start,
                    "end": clipped_end - start,
                    "source_offset": clipped_start - span["start"],
                }

    def advance(self) -> None:
        """Discard one stride of logical tokens while keeping the requested overlap."""
        stride = WINDOW_TOKENS - OVERLAP_TOKENS
        next_byte = self.offsets[stride]
        del self.bytes[: next_byte - self.byte_start]
        del self.offsets[:stride]
        while self.spans and self.spans[0]["end"] <= next_byte:
            self.spans.popleft()
        self.byte_start = next_byte
        self.token_start += stride
        self.ordinal += 1


def prepare_source(path: Path) -> Iterator[Chunk]:
    """Yield 250k-token windows with 25k overlap from a pinned read-only DuckDB file.

    Token bounds refer to the canonical stream. If a token boundary falls inside a
    UTF-8 code point, the visible slice and its citations are clipped inward without
    moving the logical bounds. Emit a shorter tail only if it adds uncovered tokens.

    :param path: Pinned Silver database file.
    :yields: Rendered windows in chronological order.
    """
    with duckdb.connect(str(path), read_only=True) as connection:
        rows = connection.execute(_OBSERVATIONS)
        buffer = _WindowBuffer(tiktoken.get_encoding(ENCODING))
        while batch := rows.fetchmany(32):
            for row in batch:
                buffer.append(row)
                while buffer.token_count >= WINDOW_TOKENS:
                    yield buffer.window(WINDOW_TOKENS)
                    buffer.advance()
        if buffer.token_count > (OVERLAP_TOKENS if buffer.ordinal else 0):
            yield buffer.window(buffer.token_count)
