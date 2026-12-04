---
title: Sliding-window scanner enrichment
date: 2026-12-04
status: piloted
---

# Sliding-window scanner enrichment

## Pipeline

Langfuse → unchanged 1:1 bronze (`stg_langfuse`) → existing dbt silver → Python scanners → new silver enrichment → gold grouped findings. Whole-run summaries/phases remain TBD.

## Prompts and windows

Inputs: run slug, pinned snapshot, task brief, selected scanner. **AS owns prompts and vocabulary.**

Planned `analysis/pipeline/scan_prompts/`:
- `base.md`: task context, data guide, shared guidance, database-row contract.
- `leakage.md`, `safety.md`: question-specific guidance; add snippets for additional questions.

Target **250k data tokens, 25k overlap, 225k stride**; reserve instructions/output space. Order by timestamp/observation ID; include agent/trace ancestry, tool text, and readable reasoning. Preserve window bytes and source maps; split oversized payloads without truncation.

**Gap:** the pilot’s `o200k_base` counts are unverified estimates for GPT-6.2 Astra Pro. Store local and API counts separately.

## New silver tables

**Proposed production schema; pilot implementation is separate.**

```mermaid
erDiagram
    int_scan_runs ||--o{ int_scan_windows : plans
    int_scan_windows ||--o{ int_scan_attempts : executes
    int_scan_attempts o|--o{ int_scan_attempts : retry_or_repair
    int_scan_attempts ||--o{ int_scan_findings : proposes
    int_scan_findings ||--o{ int_scan_evidence : supplies_citation
    int_scan_findings ||--o{ int_scan_evidence : supports
    int_scan_findings ||--o{ int_scan_tags : labels
    int_observations ||--o{ int_scan_evidence : source
    int_payloads ||--o{ int_scan_evidence : payload
```

| Table | Grain and key fields |
| --- | --- |
| `int_scan_runs` | Scanner execution: ID, source snapshot/hash, prompt/model/tokenizer versions, parameters. |
| `int_scan_windows` | Execution/window: ID, ordinal, token bounds, text/map pointers, selected scan attempt, status, saturation. |
| `int_scan_attempts` | Request: ID, window/parent FKs, kind, request hash, model/settings, tokens, costs, latency, errors. |
| `int_scan_findings` | Assessment: ID, original attempt FK, category, title, description, severity, event/validation/review states, limitations, phase. |
| `int_scan_evidence` | Citation: finding/index PK, citation-attempt FK, project/observation/payload IDs, field, quote/ranges, source hash, policy/action/result/context role. |
| `int_scan_tags` | Finding/namespace/tag PK; namespaces distinguish tags and flags. |

Runner-generated IDs stay stable on resume. Window ordinals are unique per execution. Repair attempt parents remain within their window. Evidence distinguishes direct events from quoted history.

Validate source ownership and unique quote ranges against the pinned snapshot. Citation repairs preserve finding IDs/descriptions. Quarantine invalid findings individually. **Execution success, evidence validity, and human confirmation are separate.** Keep human labels durable across dbt rebuilds; review workflow remains TBD. Derive source dimensions through joins.

## Execution

Use existing Fargate/S3, bounded concurrency/retries, request-hash checkpoints, and a spend ceiling. One writer publishes batched Parquet/`enrichment.duckdb`; dbt validates afterward. Preserve every attempt; record seconds and USD, including BYOK upstream costs. Unknown costs remain null.

Gold groups matching categories/source events while retaining original findings.

## Pilot and next steps

Twenty windows, both questions: **147 unreviewed candidate rows, 604 citations**; duplicates remain. Six citation repairs succeeded; one response stayed quarantined. **13 Python + six dbt checks passed; $370.45 upstream cost. S3 untouched.**

Before production: AS tightens categories/exclusions and supplies the task brief; resolve token accounting, reduce repeated history, record finding-cap saturation, and wire models/tests into CI.

Details: `analysis/clean-room/scanner-smoke-20261204/REPORT.md`.
