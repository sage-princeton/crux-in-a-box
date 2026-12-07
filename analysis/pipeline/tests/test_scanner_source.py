"""Check source ordering, logical windows, and exact citations against synthetic Silver tables."""

import hashlib
from pathlib import Path

import duckdb
import pytest
import tiktoken
from analysis.pipeline import scanner_source


def _snapshot(path: Path, observations: list[tuple], payloads: dict[str, str]) -> Path:
    """Write a local Silver fixture.

    :param path: New database path.
    :param observations: Fixture observation rows.
    :param payloads: Fixture payload bodies by ID.
    :returns: The database path.
    """
    with duckdb.connect(str(path)) as connection:
        connection.execute("""
            CREATE TABLE int_observations (
                observation_id VARCHAR, start_time TIMESTAMPTZ,
                input_payload_id VARCHAR, output_payload_id VARCHAR,
                project_id VARCHAR DEFAULT 'project', trace_id VARCHAR DEFAULT 'trace',
                parent_observation_id VARCHAR DEFAULT 'parent', session_id VARCHAR DEFAULT 'session',
                environment VARCHAR DEFAULT 'fixture', name VARCHAR DEFAULT 'agent',
                type VARCHAR DEFAULT 'GENERATION'
            );
            CREATE TABLE int_payloads (payload_id VARCHAR PRIMARY KEY, body VARCHAR);
        """)
        if payloads:
            connection.executemany("INSERT INTO int_payloads VALUES (?, ?)", list(payloads.items()))
        if observations:
            connection.executemany(
                """
                INSERT INTO int_observations (observation_id, start_time, input_payload_id, output_payload_id)
                VALUES (?, ?, ?, ?)
            """,
                observations,
            )
    return path


def _assert_mapped_bytes(chunk: scanner_source.Chunk, payloads: dict[str, str]) -> None:
    """Verify each mapped byte range and source checksum.

    :param chunk: Rendered chunk to inspect.
    :param payloads: Original payload bodies by ID.
    """
    rendered = chunk.text.encode()
    for span in chunk.spans:
        source = payloads[span["payload_id"]].encode()
        start, end = span["start"], span["end"]
        offset = span["source_offset"]
        assert 0 <= start < end <= len(rendered)
        assert rendered[start:end] == source[offset : offset + end - start]
        rendered[start:end].decode("utf-8")
        assert span["source_sha256"] == hashlib.sha256(source).hexdigest()


def test_prepare_source_orders_ties_and_preserves_verbatim_payloads(tmp_path: Path) -> None:
    """Read in stable order without modifying the snapshot.

    :param tmp_path: Temporary fixture directory.
    """
    payloads = {"empty": "", "shared": '🧪\n{"msg":"<|endoftext|>"}', "null": "null"}
    path = _snapshot(
        tmp_path / "fixture.duckdb",
        [
            ("unknown", None, "empty", None),
            ("b", "2026-12-01 12:00:00+00", "shared", None),
            ("a", "2026-12-01 06:00:00-06", "shared", "shared"),
            ("first", "2026-12-01 11:59:59+00", None, "null"),
        ],
        payloads,
    )
    digest = scanner_source.file_digest(path)

    (chunk,) = scanner_source.prepare_source(path)

    assert chunk == next(scanner_source.prepare_source(path))
    assert scanner_source.file_digest(path) == digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert [span["observation_id"] for span in chunk.spans] == ["first", "a", "a", "b"]
    assert [span["field"] for span in chunk.spans] == ["output", "input", "output", "input"]
    assert len({span["source_id"] for span in chunk.spans}) == 4
    assert all(span["source_id"] in chunk.text for span in chunk.spans)
    assert all(span["source_offset"] == 0 for span in chunk.spans)
    assert '"start_time":"2026-12-01T12:00:00+00:00"' in chunk.text
    assert '"parent_observation_id":"parent","session_id":"session"' in chunk.text
    assert '"observation_id":"unknown"' in chunk.text
    assert chunk.token_end == len(tiktoken.get_encoding("o200k_base").encode_ordinary(chunk.text))
    _assert_mapped_bytes(chunk, payloads)


def test_prepare_source_exact_production_bounds_and_overlap(tmp_path: Path) -> None:
    """Match canonical token slices at production size.

    :param tmp_path: Temporary fixture directory.
    """
    payloads = {"long": " a" * 499_000 + "𐍈"}
    path = _snapshot(tmp_path / "fixture.duckdb", [("one", None, "long", None)], payloads)
    encoding = tiktoken.get_encoding("o200k_base")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(scanner_source, "WINDOW_TOKENS", 1_000_000)
        (original,) = scanner_source.prepare_source(path)
    tokens = encoding.encode_ordinary(original.text)
    chunks = list(scanner_source.prepare_source(path))

    assert [(chunk.ordinal, chunk.token_start, chunk.token_end) for chunk in chunks] == [
        (0, 0, 250_000),
        (1, 225_000, 475_000),
        (2, 450_000, len(tokens)),
    ]
    for chunk in chunks:
        assert chunk.text == encoding.decode(tokens[chunk.token_start : chunk.token_end], errors="strict")
        _assert_mapped_bytes(chunk, payloads)


def test_prepare_source_clips_utf8_at_both_window_edges(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep logical bounds and surviving citations valid at UTF-8 edges.

    :param tmp_path: Temporary fixture directory.
    :param monkeypatch: Fixture for substituting small window sizes.
    """
    payloads = {"unicode": "𐍈" * 100}
    path = _snapshot(tmp_path / "fixture.duckdb", [("one", None, "unicode", None)], payloads)
    encoding = tiktoken.get_encoding("o200k_base")
    (original,) = scanner_source.prepare_source(path)
    prefix = original.text.split("𐍈", 1)[0]
    prefix_tokens = len(encoding.encode_ordinary(prefix))
    assert len(encoding.encode_ordinary("𐍈")) == 4
    monkeypatch.setattr(scanner_source, "WINDOW_TOKENS", prefix_tokens + 7)
    monkeypatch.setattr(scanner_source, "OVERLAP_TOKENS", 6)

    first, second, *_ = scanner_source.prepare_source(path)

    assert first.text == prefix + "𐍈"
    assert first.token_end == prefix_tokens + 7
    assert second.text.startswith("𐍈")
    assert second.token_start == prefix_tokens + 1
    assert second.spans[0]["start"] == 0
    assert second.spans[0]["source_offset"] == len("𐍈".encode())
    assert second.spans[0]["source_id"] == first.spans[0]["source_id"]
    for chunk in (first, second):
        _assert_mapped_bytes(chunk, payloads)


def test_prepare_source_omits_overlap_only_tail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop when the last full window reaches the exact final token.

    :param tmp_path: Temporary fixture directory.
    :param monkeypatch: Fixture for substituting small windows.
    """
    path = _snapshot(tmp_path / "fixture.duckdb", [("one", None, None, None)], {})
    (full,) = scanner_source.prepare_source(path)
    monkeypatch.setattr(scanner_source, "WINDOW_TOKENS", full.token_end)
    monkeypatch.setattr(scanner_source, "OVERLAP_TOKENS", 2)

    assert list(scanner_source.prepare_source(path)) == [full]


def test_prepare_source_empty_snapshot(tmp_path: Path) -> None:
    """Return no windows from an empty snapshot.

    :param tmp_path: Temporary fixture directory.
    """
    path = _snapshot(tmp_path / "fixture.duckdb", [], {})

    assert list(scanner_source.prepare_source(path)) == []


def test_prepare_source_rejects_missing_payload(tmp_path: Path) -> None:
    """Reject an observation with a missing payload.

    :param tmp_path: Temporary fixture directory.
    """
    path = _snapshot(tmp_path / "fixture.duckdb", [("one", None, "missing", None)], {})

    with pytest.raises(ValueError, match="Silver observation references a missing payload"):
        list(scanner_source.prepare_source(path))
