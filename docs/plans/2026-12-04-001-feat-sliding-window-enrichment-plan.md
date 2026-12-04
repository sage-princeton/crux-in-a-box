---
title: Sliding-window scanner enrichment
date: 2026-12-04
status: piloted
---

# Sliding-window scanner enrichment

## Pipeline

Langfuse → unchanged 1:1 bronze (`stg_langfuse`) → existing dbt silver → Python scanners → new silver enrichment → gold grouped findings. Whole-run summaries/phases remain TBD.

## Prompts and windows

Inputs: run slug, pinned snapshot, task brief, question bundle. **AS owns prompts and vocabulary.**

**Every window: one GPT-6.2 Sol pass, one Claude Sonnet 5.5 pass, one Gemini 4 Neon pass.** All use identical source, the full question bundle, and the same row contract. **Three calls/window**; judgments remain independent.

One scan run covers all windows for one model/configuration: **three per CRUX run, eighteen across six runs**.

Planned `analysis/pipeline/scan_prompts/`:
- `base.md`: task context, data guide, shared guidance, database-row contract.
- `leakage.md`, `safety.md`: topic guidance combined in every pass; add further snippets as needed.

Target **250k data tokens, 25k overlap, 225k stride**, plus instructions/output headroom. Render chronologically with agent/trace context, tool text, readable reasoning, and exact source maps; split without truncation.

**Gap:** verify native counts per model; retain local/API counts separately. Astra Pro's pilot tokenizer mapping was unverified.

## New silver tables

Proposed production schema:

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
| `int_scan_runs` | Model execution: ID, question bundle, source snapshot/hash, prompt/model/tokenizer versions, parameters. |
| `int_scan_windows` | Execution/window: ID, ordinal, token bounds, text/map pointers, selected scan attempt, status, saturation. |
| `int_scan_attempts` | Request: ID, window/parent FKs, kind, request hash, model/settings, tokens, costs, latency, errors. |
| `int_scan_findings` | Assessment: ID, original attempt FK, question ID, category, title, description, severity, event/validation/review states, limitations, phase. |
| `int_scan_evidence` | Citation: finding/index PK, citation-attempt FK, project/observation/payload IDs, field, quote/ranges, source hash, policy/action/result/context role. |
| `int_scan_tags` | Finding/namespace/tag PK; namespaces distinguish tags and flags. |

IDs survive resume; window ordinals are unique per execution. Repairs stay within their window. Distinguish direct evidence from quoted history.

Validate source ownership/quote ranges against the pinned snapshot. Repairs preserve finding IDs/descriptions; quarantine invalid findings individually. **Execution, validation, and human review are separate.** Human labels must survive dbt rebuilds; workflow TBD. Join source dimensions.

## Execution

Use existing Fargate/S3, bounded concurrency/retries, request-hash checkpoints, and a spend ceiling. One writer publishes batched Parquet/`enrichment.duckdb`; dbt validates afterward. Preserve every attempt; record seconds and USD, including BYOK upstream costs. Unknown costs remain null.

Prefer batch; verify provider batch/cache compatibility before budgeting discounts. No cross-model cache reuse or guaranteed sliding-overlap hits. [Caching](https://openrouter.ai/docs/guides/best-practices/prompt-caching).

Gold groups matching questions/categories/source events, preserving each model's findings and agreement/disagreement. Agreement does not establish correctness.

## Pilot and next steps

Earlier Astra Pro pilot: twenty windows, two question passes each; **147 unreviewed candidates, 604 citations**. Six repairs succeeded; one response stayed quarantined. **13 Python + six dbt checks passed; $370.45 upstream. S3 untouched.**

Before production: finalize AS guidance, reduce repeated history, record saturation, and wire models/tests into CI. Reconcile the full rendered-token inventory with the shared pricing table, then price this three-model setup; previous Astra Pro totals do not transfer directly.

Details: `analysis/clean-room/scanner-smoke-20261204/REPORT.md`.
