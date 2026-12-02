# Langfuse analysis pipeline discovery

2026-12-01

**Input:** CRUX run ID/slug. **Output:** versioned intermediate artifacts for analysis.
**Shape:** bronze source archive → silver deduplicated records → gold enriched events.

**Selected:** dlt → S3; DuckDB processing Parquet for deduplication.
**Optional:** Jev via OpenRouter for tagging.
**Proposed:** dbt Core for SQL model management; a generative model for prose.
Windowing, prompts, and phase-inference methodology remain deferred.

## AWS execution

**MVP:** ECR, ECS Fargate, S3, IAM, SSM, and CloudWatch. Launch container tasks on
demand with run/snapshot IDs; write artifacts to S3. DuckDB runs inside the AWS
task. Step Functions orchestration and retries are backlog work.

**IaC proposal:** a standalone Terraform root in `analysis/terraform/`, following
the existing monitoring pattern with separate encrypted, locked S3 state. Reuse
existing VPC/subnets; reference SSM parameters without putting secret values in
Terraform state. Build/push the container separately and pin its image digest in
the task definition. Launch tasks from Terraform outputs.

## Milestones, tools, and gaps

| Milestone | Status | Tools and output | Critical gaps |
| --- | --- | --- | --- |
| **1.1. MVP AWS infrastructure** | Not started | Terraform proposed: ECR repository, ECS cluster/Fargate task definition, S3 storage, IAM roles, SSM references, and CloudWatch logs. Build/push the image separately; run tasks on demand. | — |
| **1.2. Dump Langfuse into S3** | Not started | **dlt selected**; Parquet or similar plus extraction manifest. **Bronze must be 1:1 with Langfuse records:** preserve all fields and values, including raw payloads, metadata, IDs, hierarchy, and timestamps. Deduplication and normalization begin in silver. | Retries (backlog). |
| **2. De-dupe logs** | Not started | **DuckDB over Parquet selected:** read bronze Parquet, deduplicate, and write silver Parquet to S3, retaining source references. Bronze remains 1:1 and unchanged. | Retries (backlog). Plain dlt filesystem/Parquet output does not provide cross-load merge deduplication. |
| **3. Liberal event metadata tagging, including phases** | Not started | Python/SQL for source facts; optional Jev for semantic labels, flags, and event-level phase tags. Version annotations separately from source metadata. | Event granularity, tag vocabulary, unknown states, Jev account access, context limits, accuracy, and cost. |
| **4. High-level summarization and phases** | Not started | **Approach TBD.** Generative model candidate; readable summary and run/agent phase map linked to events. Jev supplies judgments rather than prose. | Model choice, summary scope, overlapping/revisited phases, uncertainty, and evidence support. Confirm distinction from M3 phase tags. |
| **5. Structured events with descriptions, pointers, flags, metadata** | Not started | **Approach TBD.** Python/Pydantic candidate; gold Parquet/JSONL events and evidence table, incorporating M3–M4 outputs. | Stable event IDs/schema; precise trace/observation/payload pointers; reference validation; completion checks. |

## Verified findings

- Read access confirmed for [CRUX](https://us.cloud.langfuse.com/project/cmtt04tkw03sgad0d26k5qm9d/sessions).
- Sampled records include missing session IDs and approximately two-million-character inputs. Full-run extraction and duplication rates remain untested.
- [Jev on OpenRouter](https://openrouter.ai/typesafe/jev-1.14): `typesafe/jev-1.14`, through the [Decisions API](https://openrouter.ai/docs/guides/features/decisions). Availability verified; account-specific inference and CRUX quality untested. Jev is hosted; its SDK is open source.
- Langfuse native-export entitlement remains unknown and does not block dlt.

## Shared gaps and next check

Choose AWS region/networking and task sizing. Define snapshot/schema/model/prompt versions, caching, concurrency, and inference budgets.

First validate 1.1 → 1.2 → 2 on one run; extend through M3–M5 as approaches settle. Account for every source page, preserve source attempts, and retain evidence references. No pipeline has been implemented.

## Backlog

- **Step Functions:** stage orchestration, retries/backoff, and failure recovery.
- **Dagster OSS:** evaluate orchestration and an asset UI as an alternative.
