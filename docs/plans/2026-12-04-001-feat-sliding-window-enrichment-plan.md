---
title: Sliding-window scanner enrichment
date: 2026-12-04
status: proposed
---

# Sliding-window scanner enrichment

Run simple, prompt-driven scanners over existing silver data. This covers event tagging and window-level summaries/phases; whole-run synthesis remains TBD.

## Placement

- **Bronze:** retain the single `stg_langfuse` table, 1:1 with Langfuse.
- **Silver:** add separate `int_scan_*` enrichment tables. Preserve source metadata in existing `int_tags`/`int_tag_assignments`; generated annotations have their own lineage.
- **Gold:** expose consolidated findings and, later, run summaries/phase timelines. Validation establishes structure and evidence links, not factual correctness.

This follows [medallion’s distinction between detailed enrichment and analytics](https://docs.databricks.com/aws/en/lakehouse/medallion).

```mermaid
flowchart TD
    LF[Langfuse] -->|dlt export to S3| B[Bronze: stg_langfuse · 1:1]
    B -->|dbt deduplication and normalization| S[Silver: existing int_ source tables]
    S --> W[Render text and source map<br/>250k-token windows · 25k overlap]
    P[base.md + run task context<br/>+ leakage.md OR safety.md] --> L[Python LLM scanner]
    W --> L
    L --> R[S3: raw responses and attempt records]
    R --> V[Validate row values and evidence links]
    W -->|source map| V
    V -->|dbt models and checks| E[Silver enrichment: int_scan_*]
    E --> G[Gold: consolidated findings<br/>Later: run summaries and phase timelines]
    S -->|source context| G
```

The scanner is another producer of silver data. Python makes model calls; dbt structures validated results and builds gold views. All artifacts remain in S3, with a separate enrichment database for queries.

## Inputs and windows

**Inputs:** run slug, completed silver snapshot, run task context, and selected scanner. **AS owns Scan Prompts**, including the metadata vocabulary and common database-row contract.

Proposed directory:

```text
analysis/pipeline/scan_prompts/
  base.md       # Shared template: context, data guide, general guidance, row schema
  leakage.md    # Leakage question: abstract and specific guidance
  safety.md     # Safety question: abstract and specific guidance
                # Add one Markdown snippet per additional question
```

Render `base.md` with the run task context and one selected topic snippet, in this order:

1. Context about the task the agent was working on.
2. Context about the data structure and how to cite evidence.
3. Shared guidance, then the topic's abstract and specific guidance.
4. Common row schema: required columns, types, allowed values, and evidence references.

Append the window as clearly delimited data. Run leakage and safety separately over the same window manifest; hash the base, topic snippet, and rendered context for reproducibility. Treat trace text as data. The output contract is database rows: one finding row per annotation and one evidence row per supporting span, linked by a finding reference. The runner supplies stable IDs and provenance and performs database writes; the model supplies column values and source-span references. Metadata can contain tags, flags, severity, and phase; AS defines their meanings. Zero finding rows with a completed window means a successful empty result. Raw model responses are audit artifacts, not the analysis output.

- **250,000 data tokens**, **25,000 overlap**, **225,000 stride**, independently per run; allow a shorter final window. Reserve additional context for instructions and output; reject requests that exceed the model limit.
- Render observations in stable `(start_time NULLS LAST, project_id, observation_id)` order, including parent/trace IDs, input/output/tool text, and readable reasoning. Keep encrypted reasoning source-linked. Preserve repeated histories initially; record the rendering policy/version.
- Tokenize the actual serialized text with the selected model’s tokenizer. Langfuse usage totals are not scanner input lengths.
- Persist exact window text and a source map. Split oversized payloads without truncation; every rendered span maps to its observation, payload field, and source character range.

## Proposed schema

IDs/hashes are strings, token positions are integers, metadata is JSON, timestamps are UTC. Primary keys are **bold**; references link to the named parent table.

| Table and grain | Core columns |
| --- | --- |
| `int_scan_runs`: one scanner/configuration on one snapshot | **scan_run_id**, run_slug, scanner_id, `_source_manifest_sha256`, `_source_snapshot_uri`, base/scanner/context/schema hashes, model/provider, parameters_json, tokenizer/rendering versions, status, started_at, finished_at |
| `int_scan_windows`: one planned window | **window_id**, scan_run_id, ordinal, token_start, token_end (exclusive), text_sha256, `_text_uri`, `_source_map_uri`, `_attempts_manifest_uri`, status, selected_attempt_id, input_tokens, output_tokens, latency_seconds, total_cost_usd |
| `int_scan_findings`: one window-local annotation | **finding_id**, window_id, kind, description, metadata_json |
| `int_scan_evidence`: one source span supporting a finding | **finding_id + evidence_index**, project_id, trace_id, observation_id, payload_id, field_path, char_start, char_end (exclusive), quote, `_source_sha256` |

The runner creates scan/window rows; accepted model results populate finding/evidence rows. Flexible metadata can remain a JSON-valued column.

**Validation:** check required columns, types, and AS-defined allowed values. Resolve each evidence reference against this window's source map: the observation must exist in the selected snapshot, the payload must belong to it, and the cited quote must match the specified character range. Ranges address decoded field text under the recorded rendering version. A genuine quote can still be misinterpreted; these checks establish traceability. Reject invalid attempts for retry; publish accepted finding/evidence rows together.

Evidence retains observation identity even when payloads are shared. Trace names remain in `int_traces`. Window ordinals are unique per scan; stable finding IDs include the selected attempt and result ordinal. Window metrics include all attempts; unknown costs stay null.

## Execution and storage

Use a Python runner on existing ECS Fargate/S3; dbt builds and checks enrichment tables afterward. Store rendered prompts, window manifests, raw attempts, and validated row batches under `runs/<run>/<snapshot>/enrichment/<scan_run_id>/`. Publish Parquet plus a separate `enrichment.duckdb`, joinable to the source database, to avoid rewriting large verified datasets.

Checkpoint valid windows; resume them using a hash of exact input, prompts, schema, model/settings, and tokenizer/rendering versions. Retain failed attempts, use bounded retries/concurrency, and distinguish failed, partial, and complete scans. Publish completion only when every planned window succeeds; empty input completes with zero windows.

Gold view `fct_scan_findings` selects an explicit completed scan and collapses only identical finding content plus source ranges across overlaps, retaining member finding IDs. Semantic deduplication and whole-run phase reconciliation remain TBD.

## Delivery

1. AS supplies `base.md`, `leakage.md`, and `safety.md`; pilot one scanner first. Confirm model/context capacity and a pilot spend limit.
2. Add rendering/windowing and inference under `analysis/pipeline/`; validate two adjacent windows before expanding to a full run.
3. Add models under `analysis/pipeline/dbt/models/`; extend publication in `analysis/pipeline/dbt_runner.py` and document usage in `analysis/pipeline/README.md`.

**Verification:** proposed `analysis/pipeline/tests/test_scanning.py` covers deterministic coverage/overlap, oversized and empty input, invalid rows/evidence, retries/resume, and zero findings versus failure. Add one smoke test per enrichment table under `analysis/pipeline/dbt/tests/smoke/`, plus overlap-deduplication coverage through `analysis/pipeline/tests/test_dbt_smoke.py`; run these in existing CI. Use [dbt data tests](https://docs.getdbt.com/docs/build/data-tests) for grains and references. Manually review pilot findings against cited evidence before scaling.
