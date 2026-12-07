---
title: Sliding-window scanner enrichment
date: 2026-12-04
status: implemented locally; rollout pending
---

# Sliding-window scanner enrichment

Langfuse → unchanged bronze → dbt silver → Python scanners → silver findings → gold event groups. Whole-run summaries are deferred.

## Windows and prompts

Render each pinned snapshot chronologically, retaining agent/trace context and exact source maps. Chunk once with pinned `o200k_base`: **250k data tokens, 25k overlap, 225k stride**; keep any shorter tail. Send identical prompt text and window bytes to Sonnet and Sol. The [five catalog rubrics](../../analysis/pipeline/scan_catalog/README.md) mean **10 requests/window**. Submit native OpenRouter batches by model up to 200 MB of serialized JSON; adapt to lower account/provider limits by splitting only definitively rejected (HTTP 413) submissions. Poll saved receipts. Neon is paused for new submissions; a previously accepted Neon receipt can still be reconciled.

```mermaid
flowchart TB
  S["Silver: original log payloads"] --> W["Shared window pointers: 250k tokens, 25k overlap"]
  W -->|5 rubric requests per window| A["Sonnet batches: up to 200 MB each"]
  W -->|5 rubric requests per window| B["Sol batches: up to 200 MB each"]
  A --> D["Poll by batch ID; match results by custom_id"]
  B --> D
  D --> G["DuckDB: findings, citations, one charge per batch"]
```

## Persistence and replay

One `int_windows` row describes a slice of the pinned Silver log, independent of model or rubric. Keep the source pointers and reconstruction metadata; rebuild the exact text for egress and citation checks. One `int_scan_requests` row asks one versioned question of one model for that window. **76 windows × 2 enabled models × 5 rubrics = 760 logical requests**, not 760 POSTs. The number of POSTs depends on encoded bytes per model.

Before each POST, record one `int_scan_batches` row and its ordered `int_scan_batch_items`. The manifest links each `custom_id` to the exact attempt without storing another copy of its body. Match the receipt and item IDs before saving results; never blindly replay an ambiguous submission. Record charges once in `scan_batch_usage`; a missing cost is unknown, not zero. Validate citations against pinned sources, quarantine bad findings, and group matching spans in Gold without discarding disagreement.

```mermaid
erDiagram
  direction TB
  int_windows ||--o{ int_scan_requests : supplies
  int_scan_runs ||--o{ int_scan_requests : plans
  int_scan_requests ||--o{ int_scan_attempts : executes
  int_scan_attempts ||--o| int_scan_batch_items : submitted_as
  int_scan_batches ||--|{ int_scan_batch_items : contains
  int_scan_batches ||--o| scan_batch_usage : billed_as
  int_scan_attempts ||--o{ int_scan_findings : proposes
  int_scan_findings ||--o{ int_scan_evidence : cites
  int_scan_findings ||--o{ int_scan_tags : labels
```

Legacy journals keep their stored log text. The old `int_scan_windows` name remains a read-only alias for **requests**, not shared windows. Backfill only known remote receipts; leave unknown historical send order and byte sizes null.

Offline check on the 50-observation fixture: 8 windows reconstructed byte-for-byte (4,841,026 UTF-8 bytes), with identical IDs, token bounds, and source maps. With fixture paper metadata, 80 requests fit in two ~26 MB batches, one per model. No POST was made. Opening a disposable copy of its old replay journal twice preserved the original 120 requests, all three historical batch memberships, and billing records.

## Cost decisions

| Route | Measured result | Decision |
| --- | --- | --- |
| Sonnet / Anthropic | Historical sync breakpoint: $1.169 → $0.047; 467,530 tokens reused | Keep the prefix marker in native batch items; measure hits on receipts |
| Sol / OpenAI | Historical sync breakpoint + stable key: $0.626 → $0.025; 250,099 tokens reused | Use native batch; don't project sync cache savings onto batch |
| Neon / Google | Historical 40-item batch: 23m 03s, $15.86, three cache reads | Paused; poll saved receipts only |

Two-item smoke batches: Sol cost $0.501 in 235 seconds; Neon cost $0.756 in 582 seconds. Both returned the expected item IDs with no reported cache reads or writes. Sonnet's two-item batch cost $0.608 with one cache hit. Don't assume that caches span windows or models, or that fixture results establish log-analysis quality. Report charges from each batch receipt once.

For Sol sync, place `prompt_cache_breakpoint` at the end of the shared window, set `prompt_cache_options.mode` to `explicit`, and use a stable `prompt_cache_key` for that prefix. Keep provider and schema fixed, then send the other questions after the first write. The four follow-up calls cost $2.16. Compare costs over a whole window, including cache writes and reasoning, before choosing sync or batch per route.

## Rollout

Full snapshots run on AWS, not a laptop. The [scanner CLI](../../analysis/pipeline/README.md#sliding-window-scanner) uses a worker-local DuckDB; keep the pinned Silver file available at the same path on resumed workers. Before rollout: add durable Fargate/S3 orchestration and scanner dbt checks, and validate a representative approved window with production output budgets. Automatic retries and citation repair are deferred; an ambiguous submission is never automatically replayed. [Caching](https://openrouter.ai/docs/guides/best-practices/prompt-caching) · [Batching](https://openrouter.ai/docs/batch-quickstart) · [Neon](https://docs.cloud.google.com/gemini/platform/models/gemini/4-neon).