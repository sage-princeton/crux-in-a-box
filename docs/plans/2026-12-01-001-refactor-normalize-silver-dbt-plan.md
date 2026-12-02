---
title: "refactor: Normalize silver with dbt"
type: refactor
status: completed
date: 2026-12-01
---

# Normalize silver with dbt

Build silver v3 from the existing 500-observation bronze using **dbt Core +
dbt-duckdb** on ECS Fargate. The existing prototype is Python/DuckDB; this plan
moves transformation ownership into dbt. dlt remains the bronze ingestion tool.

## Requirements

- R1: dbt owns silver models, dependencies, documentation, and data tests.
- R2: Give observations, traces, sessions, models, tools, payloads, and tags clear
  ownership; remove copied attributes and full-record JSON shadows.
- R3: Prefix bronze provenance with `_`.
- R4: Use confirmed seconds for latency and explicit USD cost names.
- R5: Reuse existing bronze, validate the 500-row sample on AWS, and download
  Parquet plus a portable DuckDB database into the clean room.
- R6: Preserve original bronze, payload values/types, missing/null distinctions,
  and reliable source references throughout migration.

## Measured duplication

Published silver v2 contains 500 observations, two traces, 89 tool-call rows,
and 554 distinct IO payloads.

| Current duplication | Removal |
| --- | --- |
| `source_fields_json` repeats projected fields and metadata: 3.07 MB of logical JSON | Remove the full-record shadow; recover complete source records through bronze provenance. |
| Tool calls repeat observation IDs, times, status, payload references, and provenance | Keep calls in observations; make tools a definition catalog. The sample has seven distinct name/description/schema combinations. |
| `trace_name`, release, and source trace tags appear on observations | Move trace attributes to traces and trace-tag assignments. |
| Model/request configuration repeats in JSON and metadata | Promote model identity; store each distinct request configuration once by payload reference. Remove aliases only after confirming equivalence. |
| Parquet and DuckDB contain the same final tables | Keep both as requested delivery formats; each is generated from the same dbt results. |

The 554 IO bodies are already deduplicated, have no orphan rows, and contain
41.9 MB of logical data. These figures are uncompressed logical sizes, not
predicted Parquet savings. Repeated messages inside different opaque IO strings
remain a separate analysis-methodology question.

## Target tables

| dbt model | Grain and owned data |
| --- | --- |
| `stg_langfuse` | Single bronze table, one row per original occurrence, including duplicate observation IDs. No deduplication. |
| `int_observations` | One winning project/observation. Event identity, parent, name/type/status, timestamps, usage, metrics, costs, dimension/payload references, and bronze provenance. Tool invocations remain observations with a `tool_id`. |
| `int_traces` | One project/trace. `trace_name`, release, and selected-observation bounds/counts. Trace attributes are joined through `trace_id`. |
| `int_sessions` | One project/nonempty session ID. Session-owned attributes and selected bounds/counts. Empty or missing session IDs produce nullable references. |
| `int_models` | One stable matched model identity/version. Model name and immutable descriptors; per-request parameters remain observation configuration. |
| `int_tools` | One distinct definition/version: name, description, parameter schema. Different schemas remain distinct even when names match. |
| `int_payloads` | One content-addressed typed value. Original IO and deduplicated request configuration; preserve opaque strings, nulls, and structured values. |
| `int_tags` | One distinct namespaced tag key/typed value. Promote first-class fields before retaining residual metadata as tags. |
| `int_tag_assignments` | Narrow association between an entity and a tag, including origin. Source trace tags attach once per trace; observation metadata attaches to observations. |

One `stg_` bronze table and eight `int_` silver tables in the portable database.
Deduplication starts in `int_observation_revisions`. Join keys are
intentional references. Keep observation-scoped environment/user/session facts at
their source scope; constancy in this sample alone does not justify hoisting them.
Preserve differing request/invocation configurations rather than assuming aliases.
Promote declared tool definitions from configuration into the catalog and retain
ordered tool-ID references when removing embedded definitions.

Only observations need `_bronze_object_key`, `_source_row`, and `_source_sha256`;
other tables reach that provenance through relationships. Any additional bronze
provenance field also starts with `_`. Original unprojected fields remain in bronze.

## Units and costs

- Rename to `latency_seconds` and `time_to_first_token_seconds`. Langfuse v2
  documents seconds; all 331 positive-duration sample records match timestamp
  differences in seconds. TTFT units are documented; this sample provides no
  comparable non-null TTFT timestamp pairs.
- Use `input_cost_usd`, `output_cost_usd`, and `total_cost_usd`; use decimal
  arithmetic for monetary calculations. Preserve reported values, including zero.
- Compute missing costs only when captured usage categories, historical rates,
  and price units are sufficient. Include cached-token and other priced categories;
  headline input-price times total input usage does not reproduce every sample cost.
- Keep unknown costs null and record whether amounts are reported or calculated.
  Totals include all applicable components; calculate totals only when complete.
  Retain only additional cost/usage breakdown categories beyond promoted columns.

## Implementation units

- [x] **1. Introduce dbt execution and bronze sources — R1, R5, R6.**
  Create `analysis/pipeline/dbt/dbt_project.yml`, local profiles, source declarations,
  staging models, and schema tests. Pin compatible dbt/adapter/DuckDB versions in
  `analysis/pipeline/requirements.in` and regenerate its lock. Update Docker
  packaging, including dbt tests. Reuse manifest-scoped S3 downloads and filename
  provenance mapping in `analysis/pipeline/silver_dataset.py`.
  Tests: `analysis/pipeline/tests/test_pipeline.py`; dbt staging tests for latest
  revisions, distinct retry IDs, project-scoped keys, and missing source files.

- [x] **2. Normalize ownership and relationships — R2, R3, R6; depends on 1.**
  Add the eight models under `analysis/pipeline/dbt/models/` and their contracts
  in `schema.yml`. Replace custom table-building logic in
  `analysis/pipeline/silver_rows.py` and `silver_tables.py`; retain lossless payload
  serialization inside a dbt Python model if needed. dbt owns transformations,
  rather than wrapping already-transformed tables.
  Tests: dbt tests under `analysis/pipeline/dbt/tests/` plus codec tests in
  `analysis/pipeline/tests/test_pipeline.py`: relationships, unique definitions,
  tags deduplicated at the proper scope, absent/null IO, Unicode/large integers,
  conflicting dimension attributes, empty tables, and `_` provenance naming.

- [x] **3. Standardize metrics and currency — R4; depends on 2.**
  Implement metrics in dbt models/macros and declare units in model documentation.
  Add dbt fixtures/tests for seconds conversion, missing/zero durations, tiny
  decimal costs, true zero versus missing costs, cache pricing, incomplete rates,
  and totals containing additional categories. Never substitute current prices
  for the captured historical pricing context.

- [x] **4. Publish and verify silver v3 — R1–R6; depends on 1–3.**
  Update `analysis/pipeline/silver_dataset.py` to invoke dbt and gate publication
  on successful dbt tests. Materialize final tables; export Parquet and a clean
  portable database containing the single bronze and eight silver physical tables. External-source
  views must not leave task-local dependencies in the delivered database.
  Publish under `silver/v3/`, then atomically switch the completion manifest.
  Preserve v2 for rollback and TablePlus sessions holding the old file open.
  Run silver-only on the existing AWS 500-row bronze, download only the new
  generation/current manifest, and update `analysis/pipeline/README.md`, discovery,
  and `analysis/vftts-v2-pipeline-report.md`.
  Tests: publication/retry/failure tests in `analysis/pipeline/tests/test_pipeline.py`;
  AWS readback must verify 500 observations, valid joins, unchanged IO values and
  bronze object versions, all artifact checksums, and older-client database access.

## Validation and rollout boundaries

Begin with the existing 500-observation snapshot. Measure actual row/byte reduction
against v2; tag/config payload counts can change while original IO remains intact.
Full-fidelity recovery follows the underscored bronze references. A failed dbt
build must leave the previous completion manifest usable. Repeated successful
builds must not duplicate entities or assignments. Retain bounded Parquet writing.

All units passed: AWS task `837fda95125f4aca84721eeac378d0cf` exited zero;
35 dbt steps passed. The downloaded database has one `stg_` and eight `int_`
physical tables. Exact IO, all eleven artifact checksums, and nine unchanged
bronze object versions were independently verified. DuckDB 1.1.3 opens the result.
No new extraction, inference,
phase methodology, orchestration framework, or production cleanup is included.
The separately completed full bronze is being reused for a silver-only retry
after its original writer exhausted memory.

## Sources

- Existing patterns: `analysis/pipeline/silver_dataset.py`, `silver_rows.py`,
  `silver_tables.py`, and `tests/test_pipeline.py`.
- [Langfuse v2 field groups and trace context](https://langfuse.com/docs/api-and-data-platform/features/public-api).
- [Langfuse latency/TTFT seconds and USD costs](https://js.reference.langfuse.com/%2F/interfaces/_langfuse_core.ObservationV2.html).
- [dbt-duckdb sources, models, and materializations](https://github.com/duckdb/dbt-duckdb).
