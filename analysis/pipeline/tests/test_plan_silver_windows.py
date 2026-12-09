"""Verify local Silver window sizing with synthetic data."""

from pathlib import Path

import duckdb
import pytest
import tiktoken
from analysis.pipeline.plan_silver_windows import batch_sizes, load_tokenizer, read_turns, summarize, windows


@pytest.fixture
def byte_tokenizer() -> tiktoken.Encoding:
    """Provide predictable offsets for tests.

    :return: A tokenizer with one token per byte.
    """
    return tiktoken.Encoding(
        "test_bytes", pat_str=r"(?s).", mergeable_ranks={bytes([i]): i for i in range(256)}, special_tokens={}
    )


@pytest.mark.parametrize(
    "records,expected",
    [
        (["ab", "cd"], [(0, 4, "abcd")]),
        (["ab", "cde"], [(0, 4, "abcd"), (3, 5, "de")]),
        (["abcé"], [(0, 4, "abc"), (3, 5, "é")]),
        ([], []),
    ],
)
def test_window_boundaries(
    byte_tokenizer: tiktoken.Encoding, records: list[str], expected: list[tuple[int, int, str]]
) -> None:
    """Emit only windows with new content, without partial UTF-8 code points.

    :param byte_tokenizer: Fixture using byte offsets.
    :param records: Rendered turns to slice.
    :param expected: Expected offsets and valid UTF-8 slices.
    """
    assert list(windows(records, byte_tokenizer, limit=4, overlap=1)) == expected


def test_batch_byte_cap() -> None:
    """Accept an exact fit, start a new batch before overflow, and reject oversized windows."""
    assert list(batch_sizes([3, 3, 3], max_bytes=21)) == [
        {"windows": 2, "proxy_bytes": 21},
        {"windows": 1, "proxy_bytes": 17},
    ]
    with pytest.raises(ValueError, match="exceeds"):
        list(batch_sizes([8], max_bytes=21))


def test_summarize_reports_metadata_only(byte_tokenizer: tiktoken.Encoding) -> None:
    """Count UTF-8 bytes and JSON escaping without returning the rendered text.

    :param byte_tokenizer: Fixture using byte offsets.
    """
    assert summarize(['é"\n'], byte_tokenizer) == {
        "windows": 1,
        "stream_tokens": 4,
        "window_tokens_with_overlap": 4,
        "proxy_batches": [{"windows": 1, "proxy_bytes": 22}],
    }


def test_wrong_vocab_rejected(tmp_path: Path) -> None:
    """Reject a nonmatching vocabulary without a download fallback.

    :param tmp_path: Pytest-managed directory for the malformed vocabulary.
    """
    vocab = tmp_path / "wrong.tiktoken"
    vocab.write_text("not a vocabulary")
    with pytest.raises(ValueError, match="checksum"):
        load_tokenizer(vocab)


def test_read_turns_uses_logged_output_and_checkpoint() -> None:
    """Render input items in order, preserve output without input, and gate retained items."""
    with duckdb.connect() as db:
        db.execute("""
            create table int_turns as select * from (values
                ('p', 'later', 'none', []::varchar[], 'out', 2),
                ('p', 'earlier', 'complete', ['compaction'], 'missing', 1)
            ) t(project_id, observation_id, snapshot_status, compaction_observation_ids, output_payload_id, start_time);
            create table int_turn_messages as select * from (values
                ('p', 'earlier', 'new', 'latest', 2), ('p', 'earlier', 'retained', 'context', 1)
            ) m(project_id, observation_id, item_class, body, item_position);
            create table int_payloads as select 'out' as payload_id, '{"logged":true}' as body;
        """)
        first, second = read_turns(db, False)
        checkpoint, unchanged = read_turns(db, True)
    assert "retained:" not in first
    assert "retained: context\nnew: latest" in checkpoint
    assert "[[output]]\n[missing]" in first
    assert second == unchanged
    assert '[no selected items]\n[[output]]\n{"logged":true}' in second
