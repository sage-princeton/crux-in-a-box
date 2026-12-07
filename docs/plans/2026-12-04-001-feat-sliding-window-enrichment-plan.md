---
title: Sliding-window scanner enrichment
date: 2026-12-04
status: implemented locally; rollout pending
---

# Sliding-window scanner enrichment

Langfuse → unchanged bronze → dbt silver → Python scanners → silver findings → gold event groups. Whole-run summaries are deferred.

## Windows and prompts

Render each pinned snapshot chronologically, retaining agent/trace context and exact source maps. Chunk once with pinned `o200k_base`: **250k data tokens, 25k overlap, 225k stride**; keep any shorter tail. Store chunks once. Render `base.md` + shared window + one question once per prompt version. Send identical text to Sonnet 5.5, GPT-6.2 Sol, and Gemini 4 Neon. Four separate prompts (AS owns the set; count TBD) mean **12 requests/window** before retries. No per-model resizing or truncation.

```mermaid
flowchart TB
  S["Pinned dbt Silver snapshot"] --> W["Render and chunk once; store text and source maps"]
  W --> O["Token offsets: W0 [0, 250k), W1 [225k, 475k), W2 [450k, 700k)"]
  O --> P["Per window and prompt: render base + shared text + one question"]
  P --> A["Sonnet 5.5: explicit cache for sequential sync"]
  P --> B["GPT-6.2 Sol: explicit cache for sync; verified batch"]
  P --> C["Gemini 4 Neon: prefer batch; budget no cache"]
  A --> D["DuckDB Silver: 12 initial requests per window at four prompts"]
  B --> D
  C --> D
  D --> G["Gold groups overlap duplicates; Silver retains citations"]
```

## Persistence and replay

Keep six tables: `int_scan_runs` (snapshot/model/prompt version), `int_scan_windows` (shared chunk, map, prompt hash), `int_scan_attempts` (each request, including empty/failed results), `int_scan_findings`, `int_scan_evidence`, `int_scan_tags`. Claim a durable work key before dispatch; resume from saved batch IDs and match results by stable `custom_id` (letters, digits, underscores, hyphens). Reconcile ambiguous submissions before retrying. Validate citations against pinned sources; quarantine invalid findings individually and preserve review labels. Gold groups overlap duplicates without discarding evidence or disagreement.

DuckDB ERD (key fields only). Each model/prompt run has work rows in `int_scan_windows`; `scan_chunks` stores the shared text, source map, and token bounds once.

```mermaid
erDiagram
  direction TB
  int_scan_runs ||--o{ int_scan_windows : plans
  scan_chunks ||--o{ int_scan_windows : supplies
  int_scan_windows ||--o{ int_scan_attempts : executes
  int_scan_attempts ||--o{ int_scan_findings : proposes
  int_scan_findings ||--o{ int_scan_evidence : cites
  int_scan_findings ||--o{ int_scan_tags : labels
  int_scan_runs {
    string run_id PK
    string snapshot_id
    string model
    string prompt_hash
  }
  scan_chunks {
    string chunk_key PK
    int ordinal
    bigint token_start
    bigint token_end
    json source_map
  }
  int_scan_windows {
    string work_id PK
    string run_id
    string chunk_key
    string state
  }
  int_scan_attempts {
    string attempt_id PK
    string work_id
    string batch_id
    string response_id
    decimal cost_usd
  }
  int_scan_findings {
    string finding_id PK
    string attempt_id
    string validation_state
    string review_status
  }
  int_scan_evidence {
    string finding_id PK
    int evidence_index PK
    string observation_id
    string payload_id
    bigint byte_start
    bigint byte_end
  }
  int_scan_tags {
    string finding_id PK
    string tag PK
  }
```

## Cost decisions

| Route | Measured result | Decision |
| --- | --- | --- |
| Sonnet / Anthropic | Explicit breakpoint: $1.169 → $0.047; 467,530 tokens reused | Use short-TTL breakpoint for sequential prompts |
| Sol / OpenAI | Explicit breakpoint + stable key: $0.626 → $0.025; 250,099 tokens reused | Use explicit caching for sync; prefer verified batch where latency permits |
| Neon / Google | Stable session: $0.755 → $0.757; zero cache reads | Budget no caching; Google documents implicit-only caching for Neon |

Two-item batches: Sol cost $0.501 in 235 seconds (60% below its original sync pair); Neon cost $0.756 in 582 seconds (50% below sync). Both returned both expected item IDs and valid fixture citations, with zero cache reads or writes. Prefer Neon batch when latency permits; Sonnet batch is pending. Don't assume batch and cache discounts stack or that caches span windows or models. Offline DuckDB replayed 24 items without duplicates. Sol and Neon passed the separate empty-result control; synthetic results don't establish log-analysis quality.

For Sol sync, place `prompt_cache_breakpoint` at the end of the shared window, set `prompt_cache_options.mode` to `explicit`, and use a stable `prompt_cache_key` for that prefix. Keep provider and schema fixed, then send the other questions after the first write. The four follow-up calls cost $2.16. Compare costs over a whole window, including cache writes and reasoning, before choosing sync or batch per route.

## Rollout

The [scanner CLI](../../analysis/pipeline/README.md#sliding-window-scanner) plans, dispatches, polls, and exports a local enrichment database. Before rollout: finalize the prompt set, add durable Fargate/S3 orchestration and scanner dbt checks, and validate a representative approved window with production output budgets. Automatic retries and citation repair are deferred; an ambiguous submission is never automatically replayed. [Caching](https://openrouter.ai/docs/guides/best-practices/prompt-caching) · [Batching](https://openrouter.ai/docs/batch-quickstart) · [Neon](https://docs.cloud.google.com/gemini/platform/models/gemini/4-neon).