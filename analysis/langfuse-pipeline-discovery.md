# Langfuse analysis pipeline discovery

2026-12-01

**Input:** CRUX run ID/slug. **Output:** versioned intermediate artifacts for analysis.
**Shape:** bronze source archive → silver deduplicated records → gold enriched events.

**Selected:** dlt → S3; dbt Core/dbt-duckdb processing Parquet for silver.
**Optional:** Jev via OpenRouter for tagging.
**Proposed:** a generative model for prose.
Windowing, prompts, and phase-inference methodology remain deferred.

## AWS execution

**MVP:** ECR, ECS Fargate, S3, IAM, SSM, and CloudWatch. Launch container tasks on
demand with run/snapshot IDs; write artifacts to S3. DuckDB runs inside the AWS
task. Step Functions orchestration and retries are backlog work.

**IaC:** a standalone Terraform root in `analysis/terraform/`, following
the existing monitoring pattern with separate encrypted, locked S3 state. Reuse
existing VPC/subnets; reference SSM parameters without putting secret values in
Terraform state. Build/push the container separately and pin its image digest in
the task definition. Launch tasks from Terraform outputs.

## Milestones, tools, and gaps

| Milestone                                                             | Status                                     | Tools and output                                                                                                                                                                                                                                             | Critical gaps                                                                                                                         |
| --------------------------------------------------------------------- | ------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------- |
| **1.1. MVP AWS infrastructure**                                       | Deployed                                   | Terraform: ECR, ECS Fargate, private S3 storage/state, IAM, SSM references, and CloudWatch. `us-east-1`; image pinned by digest; tasks run on demand.                                                                                                        | —                                                                                                                                     |
| **1.2. Dump Langfuse into S3**                                        | Complete: 6 runs; 2,636,512 observations             | **dlt:** 1:1 original API observation JSON in Parquet, exact HTTP pages, and verified extraction manifest. Single dbt bronze table: `stg_langfuse`, preserving every occurrence. Deduplication begins in silver.                                             | Retries (backlog).                                                                                                                    |
| **2. De-dupe logs**                                                   | Complete: all 6 full dbt v3 datasets verified | **dbt + DuckDB over Parquet:** eight `int_` tables: observations, traces, sessions, models, tool definitions, payloads, tags, tag assignments. Portable database also contains `stg_langfuse`. Source pointers use `_`; latency uses seconds; costs use USD. | Retries (backlog). Plain dlt filesystem/Parquet output does not provide cross-load merge deduplication.                               |
| **3. Liberal event metadata tagging, including phases**               | Not started                                | Python/SQL for source facts; optional Jev for semantic labels, flags, and event-level phase tags. Version annotations separately from source metadata.                                                                                                       | Event granularity, tag vocabulary, unknown states, Jev account access, context limits, accuracy, and cost.                            |
| **4. High-level summarization and phases**                            | Not started                                | **Approach TBD.** Generative model candidate; readable summary and run/agent phase map linked to events. Jev supplies judgments rather than prose.                                                                                                           | Model choice, summary scope, overlapping/revisited phases, uncertainty, and evidence support. Confirm distinction from M3 phase tags. |
| **5. Structured events with descriptions, pointers, flags, metadata** | Not started                                | **Approach TBD.** Python/Pydantic candidate; gold Parquet/JSONL events and evidence table, incorporating M3–M4 outputs.                                                                                                                                      | Stable event IDs/schema; precise trace/observation/payload pointers; reference validation; completion checks.                         |

## Verified findings

- Read access confirmed for [CRUX](https://us.cloud.langfuse.com/project/cmtt04tkw03sgad0d26k5qm9d/sessions).
- AWS slices and six full datasets passed: 2,636,512 bronze/silver observations; all 35 dbt steps per run passed. Independent readback confirms winning revisions, source hashes, references, artifact sizes, and unchanged bronze. [Progress](six-run-pipeline-progress.md) · [Durations](six-run-pipeline-durations.md).
- [Jev on OpenRouter](https://openrouter.ai/typesafe/jev-1.14): `typesafe/jev-1.14`, through the [Decisions API](https://openrouter.ai/docs/guides/features/decisions). Availability verified; account-specific inference and CRUX quality untested. Jev is hosted; its SDK is open source.
- Langfuse native-export entitlement remains unknown and does not block dlt.

## Shared gaps and next check

M1–M2 implementation and operations: [pipeline guide](pipeline/README.md).
M3–M5 still need schema/model/prompt versions, caching, concurrency, and inference budgets.

Extend through M3–M5 as approaches settle.

## Backlog

- **Step Functions:** stage orchestration, retries/backoff, and failure recovery.
- **Dagster OSS:** evaluate orchestration and an asset UI as an alternative.
