---
status: ready
priority: p1
issue_id: "001"
tags: [analysis, aws, langfuse]
dependencies: []
---

# Execute Langfuse milestones 1 and 2 for vftts-v2

## Problem Statement

Build and deploy the MVP AWS infrastructure, lossless dlt bronze export, and
DuckDB silver deduplication, proving a thin slice before processing the full run.

## Findings

- Discovery: `analysis/langfuse-pipeline-discovery.md`.
- Branch: `andrew/langfuse-pipeline`; preserve existing discovery edits.
- Named AWS profile's SSO session is expired; supplied session works for account 881004720495.
- Docker is available through OrbStack. Langfuse metadata requires explicit expansion.

## Proposed Solutions

Implement focused Python components plus a standalone Terraform stack. Preserve
source observation JSON inside Parquet and verify source/archive equivalence.
Deploy container jobs; leave Step Functions and analytical enrichment in backlog.

## Recommended Action

Execute the user's authorized AWS thin-slice and full-dataset run. Keep credentials
and raw run data in the gitignored clean room. Review and test before deployment.

## Acceptance Criteria

- [x] AWS access, source run mapping, and dataset coverage established.
- [x] dlt bronze and DuckDB silver implemented with meaningful tests.
- [ ] Terraform resources and immutable container deployed.
- [ ] Thin slice passes source/bronze equality and silver verification on AWS.
- [ ] Full vftts-v2 dataset processed and verified; counts and locations reported.
- [ ] Documentation, discovery status, and operational findings updated.

## Work Log

### 2026-12-01 — Start

Read discovery, repository instructions, and execution skill. User explicitly
authorized AWS provisioning and running the proof of concept and full dataset.

Confirmed CRUX project and vftts-v2 environment/session. Metrics reports 187,413
observations in the environment. Include environment-matching records even when
session is empty, plus session-matching records outside that environment. Existing
public CRUX subnets are available; SSM uses alias/aws/ssm. Docker runs on OrbStack.
User requested incremental commits.

### 2026-12-01 — Implementation and deployment preparation

Implemented the lossless observation exporter, exact HTTP page archive,
independent source/Parquet verification, and DuckDB silver revision selection.
Eleven tests, Ruff, mypy, and pydoclint pass. Terraform validates; the reviewed
bootstrap plan creates 19 resources without modifying existing infrastructure.
Sequential review evidence is recorded in the ce-review run directory.

Commit `270cb4d` records the pipeline implementation. AWS apply failed during
credential validation: both the supplied temporary session and the configured
`crux` SSO token expired. No resources were created. Requested an SSO refresh;
continue local storage integration and container preparation while waiting.
