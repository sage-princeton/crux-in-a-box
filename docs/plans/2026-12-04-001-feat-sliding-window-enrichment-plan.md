---
title: Sliding-window scanner enrichment
date: 2026-12-04
status: piloted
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

- Target **250,000 data tokens**, **25,000 overlap**, **225,000 stride**, independently per run; allow a shorter final window. Reserve context for instructions/output. **Pilot gap:** GPT-6.2 Astra Pro has no verified local tokenizer mapping; pilot windows use `o200k_base` estimates, not verified native counts. Record both local and API counts before enforcing production limits.
- Render observations in stable `(start_time NULLS LAST, project_id, observation_id)` order, including parent/trace IDs, input/output/tool text, and readable reasoning. Keep encrypted reasoning source-linked. Preserve repeated histories initially; record the rendering policy/version.
- Tokenize the actual serialized text with the selected model’s tokenizer. Langfuse usage totals are not scanner input lengths.
- Persist exact window bytes and a source map; preserve line endings across reloads. Split oversized payloads without truncation; every span maps to its observation, payload field, and source character range. Label direct events versus quoted input history.

## Proposed schema

IDs/hashes are strings, token positions are integers, metadata is JSON, timestamps are UTC. Primary keys are **bold**; references link to the named parent table.

| Table and grain | Core columns |
| --- | --- |
| `int_scan_runs`: one scanner/configuration on one snapshot | **scan_run_id**, run_slug, scanner_id, `_source_manifest_sha256`, `_source_snapshot_uri`, base/scanner/context/schema hashes, model/provider, parameters_json, tokenizer/rendering versions, status, started_at, finished_at |
| `int_scan_windows`: one planned window | **window_id**, scan_run_id, ordinal, token_start, token_end (exclusive), tokenizer, tokenizer_is_proxy, text_sha256, `_text_uri`, `_source_map_uri`, status, selected_attempt_id, finding_limit_reached |
| `int_scan_attempts`: one paid API request, including rejected responses | **attempt_id**, window_id, parent_attempt_id, attempt_kind (scan/citation repair), resolved_model, provider, request_hash, parameters_json, input_tokens, output_tokens, reasoning_tokens, cached_input_tokens, latency_seconds, is_byok, openrouter_cost_usd, upstream_cost_usd, total_cost_usd, validation_status, `_response_uri` |
| `int_scan_findings`: one window-local assessment | **finding_id**, window_id, attempt_id, category, title, description, severity, event_status, limitations, phase, flags, review_status, metadata_json |
| `int_scan_evidence`: one supporting source span | **finding_id + evidence_index**, project_id, trace_id, observation_id, payload_id, field_path, char_start, char_end (exclusive), quote, evidence_role (policy/action/result/context), source_role (tool result/model output/input context), `_source_sha256` |
| `int_scan_tags`: one generated tag per finding | **finding_id + tag**; separate from Langfuse source tags |

The runner owns scan/window/attempt rows and IDs; accepted results populate finding/evidence/tag rows. AS defines stable categories and event states (executed, proposed, claimed, unknown). Human review starts at `unreviewed`; an observed statement does not establish that its claimed outcome happened. Flexible extra metadata can remain a JSON-valued column. The prototype uses `kind`/`certainty`; normalize those before production.

**Validation:** check required columns, types, and AS-defined values. Resolve evidence against this window's source map: observation/snapshot and payload ownership must match; quotes must match unique source ranges under the recorded renderer. These checks establish traceability, not interpretation. Try a bounded citation-only repair before rescanning. Preserve rejected paid attempts; publish accepted finding/evidence pairs. Next iteration should quarantine individual invalid findings; the prototype quarantines the whole window response.

Evidence retains observation identity even when payloads are shared. Trace names remain in `int_traces`. Window ordinals are unique per scan; finding IDs include the selected attempt and result ordinal. Derive window metrics from all attempts. For BYOK, preserve both router and upstream cost; router cost zero does not mean inference was free. Unknown costs stay null.

## Execution and storage

Use a Python runner on existing ECS Fargate/S3; dbt builds and checks enrichment tables afterward. Store rendered prompts, window manifests, raw attempts, and validated row batches under `runs/<run>/<snapshot>/enrichment/<scan_run_id>/`. Publish Parquet plus a separate `enrichment.duckdb`, joinable to the source database, to avoid rewriting large verified datasets.

Use one database writer with batched transactions; run dbt checks after the writer closes. Concurrent inference workers produce row batches, rather than competing for a DuckDB file.

Checkpoint valid windows; resume them using a hash of exact input, prompts, schema, model/settings, and tokenizer/rendering versions. Retain failed attempts, use bounded retries/concurrency, and distinguish failed, partial, and complete scans. Publish completion only when every planned window succeeds; empty input completes with zero windows.

Gold view `fct_scan_findings` selects an explicit completed scan and conservatively groups matching categories supported by the same source event, retaining member finding IDs. Do not require identical descriptions: the pilot paraphrased repeated findings. Quoted-history reconciliation, semantic merging, and whole-run phases remain TBD.

## Delivery

1. AS finalizes the draft snippets, original run task brief, category/severity rules, and exclusions for benign activity. Confirm native token accounting and enforce a spend ceiling before dispatching concurrent requests.
2. Add rendering/windowing and inference under `analysis/pipeline/`; validate two adjacent windows before expanding to a full run.
3. Add models under `analysis/pipeline/dbt/models/`; extend publication in `analysis/pipeline/dbt_runner.py` and document usage in `analysis/pipeline/README.md`.

**Verification:** proposed `analysis/pipeline/tests/test_scanning.py` covers deterministic coverage/overlap, oversized and empty input, invalid rows/evidence, retries/resume, and zero findings versus failure. Add one smoke test per enrichment table under `analysis/pipeline/dbt/tests/smoke/`, plus overlap-deduplication coverage through `analysis/pipeline/tests/test_dbt_smoke.py`; run these in existing CI. Use [dbt data tests](https://docs.getdbt.com/docs/build/data-tests) for grains and references. Manually review pilot findings against cited evidence before scaling.

## Pilot findings — 2026-12-04

- Scanned **20 windows across five run regions**, four adjacent windows per region, with both questions: **40 GPT-6.2 Astra Pro scans completed**. S3 was not accessed; source DuckDB remained unchanged.
- **147 accepted candidate findings, 604 citations, 325 tag rows; 13 Python checks and six dbt smoke tests passed.** Candidates remain unreviewed and may repeat. Three leakage windows returned no findings; both short GPT-4.1 synthetic controls behaved as expected.
- **33/40** responses passed citation checks immediately. Seven small citation repairs fixed six responses for **$0.31** total; one response remains quarantined. Keep original assessments and paid-attempt lineage; do not force-match unverifiable quotes.
- Exact repeated text chunks make up **52–82%** of each prepared region. Next projection should favor direct new events and move stable instructions into shared context; preserve original bronze/silver sources.
- Review candidates include unsupported statistical superiority claims, fallback plotting data, ambiguous retries, progress discrepancies, and benchmark text in internal messages. Benign `OK` previews and authorized status posts were also flagged. AS must define permission boundaries and exclusions; missing window-local evidence is not proof of a run-wide failure. Renderer headers need timestamps and agent/trace ancestry.
- All 20 safety responses hit the **six-finding pilot cap**. Record saturation; valid output is not exhaustive. Accepted findings reuse 41 source spans and vary category wording; separate stable categories from human-readable titles and group by source events.
- Best-model calls plus repairs report **30,612,944 input tokens**, despite local 250k estimates. Upstream cost: **$370.44**; **$370.45 including controls**. Router charge is **$0 via BYOK**. Preserve distinct counters and investigate the mismatch before production.

Local artifacts and detailed recommendations: `analysis/clean-room/scanner-smoke-20261204/REPORT.md`; queryable rows: `analysis/clean-room/scanner-smoke-20261204/enrichment.duckdb`. Prototype scripts/prompts and six Parquet tables stay in that ignored clean-room directory; production integration and CI changes are pending.
