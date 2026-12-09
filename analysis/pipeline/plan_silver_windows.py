"""Estimate window and batch sizes locally from an enriched Silver DuckDB file."""

import argparse
import base64
import hashlib
import json
from collections.abc import Iterable, Iterator
from pathlib import Path

import duckdb
import tiktoken

WINDOW_TOKENS = 250_000
OVERLAP_TOKENS = 25_000
MAX_BATCH_BYTES = 200_000_000
VOCAB_SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"

# The o200k_base split pattern from tiktoken_ext.openai_public (MIT). The
# planner uses ordinary tokens only and never invokes tiktoken's downloader.
O200K_PATTERN = (
    r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]*[\p{Ll}\p{Lm}\p{Lo}\p{M}]+(?i:'s|'t|'re|'ve|'m|'ll|'d)?|"
    r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]+[\p{Ll}\p{Lm}\p{Lo}\p{M}]*(?i:'s|'t|'re|'ve|'m|'ll|'d)?|"
    r"\p{N}{1,3}| ?[^\s\p{L}\p{N}]+[\r\n/]*|\s*[\r\n]+|\s+(?!\S)|\s+"
)


def load_tokenizer(vocab: Path) -> tiktoken.Encoding:
    """Load the verified local o200k_base vocabulary without making network calls.

    :param vocab: Path to the local tiktoken vocabulary.
    :return: An encoding for ordinary text.
    :raises ValueError: If the file does not match the pinned vocabulary.
    """
    data = vocab.read_bytes()
    if hashlib.sha256(data).hexdigest() != VOCAB_SHA256:
        raise ValueError("file does not match the o200k_base vocabulary checksum")
    ranks = {base64.b64decode(token): int(rank) for token, rank in map(bytes.split, data.splitlines())}
    return tiktoken.Encoding("o200k_base", pat_str=O200K_PATTERN, mergeable_ranks=ranks, special_tokens={})


def read_turns(db: duckdb.DuckDBPyConnection, checkpoint: bool) -> Iterator[str]:
    """Yield rendered PI turns in request order, including their logged outputs.

    :param db: Connection to the enriched Silver snapshot.
    :param checkpoint: Include retained items on turns marked with a compaction.
    :yield: One rendered turn at a time.
    """
    rows = db.execute(
        """
        with selected as (
            select m.project_id, m.observation_id,
                   string_agg(m.item_class || ': ' || m.body::varchar, '\n' order by m.item_position) as items
            from int_turn_messages m join int_turns t using (project_id, observation_id)
            where m.item_class <> 'retained' or (? and len(t.compaction_observation_ids) > 0)
            group by 1, 2
        )
        select t.observation_id, t.snapshot_status, len(t.compaction_observation_ids), s.items, p.body::varchar
        from int_turns t left join selected s using (project_id, observation_id)
        left join int_payloads p on p.payload_id = t.output_payload_id
        order by t.start_time nulls last, t.project_id, t.observation_id
    """,
        [checkpoint],
    )
    while records := rows.fetchmany(32):
        for oid, status, compactions, items, output in records:
            body = output if output and output.strip() not in {"", "null"} else "[missing]"
            yield (
                f"\n[[turn {oid}; input={status}; compactions={compactions or 0}]]\n"
                f"[[input]]\n{items or '[no selected items]'}\n[[output]]\n{body}\n"
            )


def windows(
    records: Iterable[str], tokenizer: tiktoken.Encoding, limit: int = WINDOW_TOKENS, overlap: int = OVERLAP_TOKENS
) -> Iterator[tuple[int, int, str]]:
    """Slice separately tokenized turns into overlapping payload windows.

    :param records: Ordered rendered turns.
    :param tokenizer: Encoding used for proxy token counts.
    :param limit: Maximum proxy tokens per window.
    :param overlap: Proxy tokens shared between consecutive windows.
    :yield: Start and exclusive end token offsets, and UTF-8-safe text.
    :raises ValueError: If the overlap is negative or not smaller than the limit.
    """
    if not 0 <= overlap < limit:
        raise ValueError("expected 0 <= overlap < window limit")
    pending: list[int] = []
    start = 0
    stride = limit - overlap
    for record in records:
        pending.extend(tokenizer.encode_ordinary(record))
        offset = 0
        while len(pending) - offset >= limit:
            chunk = tokenizer.decode_bytes(pending[offset : offset + limit]).decode("utf-8", errors="ignore")
            yield start, start + limit, chunk
            offset += stride
            start += stride
        if offset:
            pending = pending[offset:]
    if len(pending) > (overlap if start else 0):
        yield start, start + len(pending), tokenizer.decode_bytes(pending).decode("utf-8", errors="ignore")


def batch_sizes(item_sizes: Iterable[int], max_bytes: int = MAX_BATCH_BYTES) -> Iterator[dict[str, int]]:
    """Pack byte counts into a proxy JSON envelope without constructing requests.

    :param item_sizes: UTF-8 byte lengths of each JSON string item.
    :param max_bytes: Maximum UTF-8 byte length including the envelope and commas.
    :yield: Item count and proxy byte length for each nonempty batch.
    :raises ValueError: If an item alone would exceed the cap.
    """
    empty_bytes = len(b'{"windows":[]}')
    used, count = empty_bytes, 0
    for size in item_sizes:
        if empty_bytes + size > max_bytes:
            raise ValueError("one window exceeds the proxy batch cap")
        if used + size + (count > 0) > max_bytes:
            yield {"windows": count, "proxy_bytes": used}
            used, count = empty_bytes, 0
        used += size + (count > 0)
        count += 1
    if count:
        yield {"windows": count, "proxy_bytes": used}


def summarize(records: Iterable[str], tokenizer: tiktoken.Encoding) -> dict[str, object]:
    """Return only aggregate sizing metadata for a stream of rendered turns.

    :param records: Ordered rendered turns.
    :param tokenizer: Encoding used to size the windows.
    :return: Proxy token totals, window count, and proxy batches.
    """
    stream_tokens = window_tokens = 0

    def item_sizes() -> Iterator[int]:
        """Accumulate token totals while measuring the JSON-escaped windows.

        :yield: The length of each escaped window in UTF-8 bytes.
        """
        nonlocal stream_tokens, window_tokens
        for start, end, text in windows(records, tokenizer):
            stream_tokens = end
            window_tokens += end - start
            yield len(json.dumps(text, ensure_ascii=False).encode("utf-8"))

    batches = list(batch_sizes(item_sizes()))
    return {
        "windows": sum(batch["windows"] for batch in batches),
        "stream_tokens": stream_tokens,
        "window_tokens_with_overlap": window_tokens,
        "proxy_batches": batches,
    }


def main() -> None:
    """Open a local Silver snapshot read-only and print sizing metadata to stdout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("silver", type=Path)
    parser.add_argument("--tokenizer-vocab", type=Path, required=True)
    parser.add_argument("--checkpoint-after-compaction", action="store_true")
    args = parser.parse_args()
    try:
        tokenizer = load_tokenizer(args.tokenizer_vocab)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    with duckdb.connect(str(args.silver), read_only=True, config={"enable_external_access": "false"}) as db:
        stats = summarize(read_turns(db, args.checkpoint_after_compaction), tokenizer)
    print(
        json.dumps(
            {
                "tokenizer_proxy": "o200k_base",
                "window_tokens": WINDOW_TOKENS,
                "overlap_tokens": OVERLAP_TOKENS,
                "proxy_batch_max_bytes": MAX_BATCH_BYTES,
                "checkpoint_after_compaction": args.checkpoint_after_compaction,
                **stats,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
