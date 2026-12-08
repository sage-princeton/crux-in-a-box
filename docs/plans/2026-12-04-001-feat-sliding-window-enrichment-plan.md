---
title: Sliding-window scanner enrichment
date: 2026-12-04
status: scanner and AWS worker implemented; production deployment and canary pending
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

Use the [dedicated Fargate scanner](../../analysis/pipeline/README.md#full-snapshot-scanner-on-aws) for full snapshots. `plan`, `submit`, `poll`, and `export` share a single-writer S3 checkpoint. Each worker restores the journal and, when needed, verifies and stages Silver at its pinned path. A pre-POST checkpoint prevents duplicate submission after task replacement; terminal receipts and charges are checkpointed together. Export runs independent read-only dbt checks before publishing its manifest. Production deployment and a representative approved canary remain operator steps. No automatic scheduling, ambiguous POST replay, or citation repair. [Caching](https://openrouter.ai/docs/guides/best-practices/prompt-caching) · [Batching](https://openrouter.ai/docs/batch-quickstart).

## Six-run cost estimate and assumptions (Dec 7)

**$671k in model charges for one pass including Neon; $598k–$1.06M under the VFTTS low/high scenarios.** Neon accounts for about half the total. Leaving it paused reduces the central estimate to **$330k** for Sonnet and Sol. Neither scenario authorizes a run.

### Where the money goes: models

| Model | Six-run estimate | Share | Five rubrics per full 250k window | Measured 40-request batch | Requests with cache reads |
| --- | ---: | ---: | ---: | ---: | ---: |
| Neon | $341k | 51% | $2.06 | $15.855 | 3/40 |
| Sol | $209k | 31% | $1.27 | $9.724 | 0/40 |
| Sonnet | $121k | 18% | $0.73 | $5.599 | 29/40 |
| **Total** | **$671k** | **100%** | **$4.06** | **$31.178** | **32/120** |

The last two columns are **observed**; the full-window and six-run columns are **estimates**. Each receipt includes input, output, and the provider’s actual batch and cache pricing. The blend worked out to about **$1.44 Neon, $1.01 Sol, and $0.39 Sonnet per million provider-reported input tokens**, with output charges included in the numerator. These are effective replay rates, not list prices; the providers tokenize the same log differently. A cache read means at least part of the request was reused, not that the entire request was free. No further discount is applied.

### Where the money goes: runs

| Full snapshot | DuckDB size (decimal GB) | Estimated model charges (USD) |
| --- | ---: | ---: |
| VLM PA | 62.56 | $190k |
| Inductive Forecasting | 51.24 | $156k |
| TabPFN | 38.92 | $118k |
| Contrastive RL | 32.42 | $99k |
| MLLM Misuse | 17.72 | $54k |
| VFTTS | 17.72 | $54k |
| **Total** | **220.57** | **$671k** |

### What the estimate rests on

**Measured inputs.** Database sizes are the exact `runs[].database.bytes` for `silver/v3/analysis.duckdb` in the S3 completion manifest (`runs/_batches/six-runs-20261203-a/completion.json`, verified Dec 4; no fresh S3 read for this estimate). VFTTS uses `full-20261202-a`; the other five use `full-20261203-a`. These are whole database files, not the sizes of the text sent to the models.

For VFTTS, 187,413 observations reference 7.941 GB of input/output, counting repeated references. Sampling 1,024 payload byte positions and 512 observation headers estimated 2.99B canonical tokens, or ~13,300 windows. Its 50-observation native batch replay covered 8 windows (1,919,509 data tokens including overlap) and billed **$5.599 Sonnet + $9.724 Sol + $15.855 Neon = $31.18**. Of 40 requests per model, reported cache reads occurred on 29 Sonnet, 0 Sol, and 3 Neon requests. These charges already include actual batch pricing and cache behavior; no additional discount or sync cache benefit is applied.

**How to reproduce the estimate.** Normalize the replay to a full window: `$31.17773 × 250,000 / 1,919,509 ≈ $4.06` across all 15 requests. Apply that to the estimated VFTTS inventory for a rounded **$53,900** baseline. For each run, use `VFTTS baseline × run DB bytes / 17,716,490,240`. All six total 220,573,802,496 bytes, or **12.4502× VFTTS**. Multiplying that ratio by **$48,000 / $53,900 / $85,000** produces the low / central / high estimates; round only after scaling.

**What must hold for the estimate to transfer:**

- One pass: 250k data-token windows, 25k overlap, five rubric prompts per model, Sonnet + Sol + Neon. No paid retries, replays, or citation repairs. Grouping requests into larger batches does not earn a second discount.
- The other five runs are assumed to produce as many scannable tokens per **database GB** as VFTTS. This is the largest unmeasured assumption: DuckDB compression, metadata, and repeated payload references can change that ratio. Only VFTTS was sampled for tokens.
- The base case assumes comparable provider prices, provider-token counts per window, output lengths, and cache behavior. The replay predates the current prompt catalog; it is a pricing sample, not a full-run bill. The low/high figures are planning scenarios, not measured bounds, a confidence interval, or a spending cap. They do not bound the cross-run database-size error.
- Model charges only: excludes AWS compute, storage and network charges. To tighten the estimate, count windows on AWS without inference for each snapshot, then price a representative approved batch per run.