"""Check source ordering, logical windows, and exact citations against synthetic Silver tables."""

import hashlib
import json
from pathlib import Path

import duckdb
import pytest
import tiktoken
from analysis.pipeline import scanner_source
from analysis.pipeline.window_inventory import initialize_windows, load_window, materialize_windows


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
    expected = list(scanner_source.prepare_source(path))
    with duckdb.connect() as db:
        assert materialize_windows(db, path, "overlap") == len(expected)
        monkeypatch.setattr(tiktoken, "get_encoding", lambda _: pytest.fail("retokenized during load"))
        keys = db.execute("select window_id from int_windows order by ordinal").fetchall()
        for (key,), chunk in zip(keys, expected, strict=True):
            text, source_map = load_window(db, key)
            assert text == chunk.text and json.loads(source_map) == chunk.spans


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


def test_window_inventory_reopens_without_rerendering(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Persist one shared window, reuse it after restart and reject a changed source.

    :param tmp_path: Temporary source and inventory directory.
    :param monkeypatch: Fixture to detect an unwanted second render.
    """
    path = _snapshot(tmp_path / "silver.duckdb", [("one", None, "p", "p")], {"p": "unpersisted 🧪 sample"})
    (original,) = scanner_source.prepare_source(path)
    journal = tmp_path / "windows.duckdb"
    with duckdb.connect(str(journal)) as db:
        assert materialize_windows(db, path, "mini") == 1
        row = db.sql("select window_id, token_start, token_end, source_map from int_windows").fetchall()[0]
        assert len(row[0]) == 64 and row[1] == 0 < row[2] and "source_sha256" in row[3]
        assert "log_text" not in {column[0] for column in db.execute("describe scan_chunks").fetchall()}
        gaps = db.execute("select literal_gaps from scan_chunks").fetchall()[0][0]
        assert "unpersisted" not in gaps
    monkeypatch.setattr("analysis.pipeline.window_inventory.prepare_source", lambda _: pytest.fail("rendered twice"))
    with duckdb.connect(str(journal)) as db:
        assert materialize_windows(db, path, "mini") == 1
        assert load_window(db, row[0]) == (original.text, row[3])
        with duckdb.connect(str(path)) as silver:
            silver.execute("update int_payloads set body='changed'")
        with pytest.raises(ValueError, match="different Silver file"):
            materialize_windows(db, path, "mini")
        with pytest.raises(ValueError, match="no longer matches"):
            load_window(db, row[0])
        assert db.sql("select window_id from int_windows").fetchall() == [(row[0],)]


def test_window_inventory_rolls_back_invalid_source(tmp_path: Path) -> None:
    """Allow a corrected source to be rendered after a failed first import.

    :param tmp_path: Temporary fixture directory.
    """
    path = _snapshot(tmp_path / "silver.duckdb", [("one", None, "p", None)], {})
    with duckdb.connect(":memory:") as db:
        with pytest.raises(ValueError, match="missing payload"):
            materialize_windows(db, path, "mini")
        with duckdb.connect(str(path)) as silver:
            silver.execute("insert into int_payloads values ('p', 'repaired')")
        assert materialize_windows(db, path, "mini") == 1


def test_window_inventory_loads_legacy_text() -> None:
    """Reuse old text and source map without requiring the old Silver file."""
    with duckdb.connect() as db:
        db.execute("""
            create table scan_chunks (chunk_key varchar, snapshot_id varchar, ordinal integer,
                token_start bigint, token_end bigint, log_text varchar, source_map json);
            insert into scan_chunks values ('old', 'snapshot', 0, 0, 1, 'legacy 🧪', '[]');
            create view int_windows as select *, chunk_key as window_id from scan_chunks;
        """)
        initialize_windows(db)
        assert load_window(db, "old") == ("legacy 🧪", "[]")
        assert db.execute("select * from int_windows").fetchall() == [("old", "snapshot", 0, 0, 1, "[]")]
        assert db.execute("select log_text from scan_chunks").fetchall() == [("legacy 🧪",)]


def test_window_inventory_rejects_tampered_framing(tmp_path: Path) -> None:
    """Detect updated literal gaps even in a window with no payload spans.

    :param tmp_path: Temporary Silver fixture directory.
    """
    path = _snapshot(tmp_path / "silver.duckdb", [("one", None, None, None)], {})
    with duckdb.connect() as db:
        assert materialize_windows(db, path, "snapshot") == 1
        (key,) = db.execute("select window_id from int_windows").fetchall()[0]
        db.execute("update scan_chunks set literal_gaps='[\"not original framing\"]'")
        with pytest.raises(ValueError, match="inventory checksum"):
            load_window(db, key)
