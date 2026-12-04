---
status: complete
priority: p1
issue_id: "002"
tags: [analysis, aws, langfuse, batch]
dependencies: []
---

# Process the six long research runs in parallel

## Problem Statement

Run the existing lossless bronze and dbt silver pipeline for all six confirmed
Langfuse research slugs, publish to S3, and track progress through verification.

## Findings

- Live source total: 2,636,512 observations across six slugs.
- Deployed task definition `crux-analysis:4` uses tested image revision `510a342`;
  4 vCPU, 16 GiB RAM, 200 GiB scratch. Fargate quota is 140 on-demand vCPUs.
- Existing `vftts-v2/full-20261202-a` has verified bronze/silver. Reuse requires
  the complete current source identity inventory, count, and metadata keys to match.
- Current batch receipts, dashboard, and monitoring logs are in the ignored
  `analysis/clean-room/six-runs-20261203-a/` directory.

## Proposed Solutions

Launch independent on-demand ECS tasks concurrently, each with its own run/snapshot
S3 prefix. Reuse the deployed pipeline; no new infrastructure or orchestration framework.

## Recommended Action

Execute the user's explicitly authorized parallel batch. Use manifests as stage
completion gates and independently check final revisions and relationships through
S3 column reads. Reload renewed operator credentials between monitoring polls.

## Acceptance Criteria

- [x] Confirm all six source slugs and live counts.
- [x] Launch five fresh full runs concurrently under `full-20261203-a`.
- [x] Confirm unchanged VFTTS coverage and launch its AWS validation/reuse task.
- [x] Start persistent progress tracking locally and in private S3.
- [x] Every run has complete, matching, verified bronze/silver artifacts.
- [x] Independent readback passes for all six runs.
- [x] Record final counts, failures/recovery, and S3 locations.

## Work Log

### 2026-12-03 — Parallel batch started

At 17:05 UTC, launched MLLM, VLM-PA, TabPFN, contrastive RL, and forecasting
concurrently. Common selection: 2020-01-01 through 2026-12-03 17:00 UTC, exclusive.
VFTTS's current complete source inventory is being compared with the existing
verified snapshot before choosing reuse or a fresh extraction.

All five fresh tasks reached RUNNING and are inventorying source identities and
metadata before archiving. Persistent progress monitor and per-run independent
readback verification are installed. Source data and credentials remain ignored;
only the human-readable progress report is tracked.

Tracking: `analysis/six-run-pipeline-progress.md` and private
`s3://crux-analysis-881004720495-us-east-1/runs/_batches/six-runs-20261203-a/`.

### 2026-12-03 — All six AWS tasks running

VFTTS live count (187,413), full revision-identity multiset, and all metadata keys
match its completed snapshot. Submitted its AWS revalidation task at 17:14:43 UTC,
reusing `full-20261202-a`. The other five snapshots are `full-20261203-a`.
All six tasks are concurrent. MLLM began bronze page archival by 17:15 UTC;
larger jobs remain in their metadata/revision inventory phase. The operator
dashboard distinguishes source inventory, archive progress, verified bronze,
silver transformation, independent readback, and completion.

### 2026-12-03 — VFTTS revalidated; remaining five tasks running

VFTTS AWS task exited zero. Independent current-batch S3 readback passed for all
187,413 exact winning revisions, source hash multiset, unchanged bronze version,
dimension/payload/tag references, all 35 dbt outcomes, and eleven artifact sizes.
Evidence: `analysis/clean-room/six-runs-20261203-a/verification/vftts-v2.json`.

Persistent monitor script: `analysis/clean-room/watch_six_runs.py`; PID and log are
in the batch directory. It polls all tasks, updates local/S3 dashboards, and runs
`verify_batch_run.py` serially for completed datasets to bound local memory.
It reloads the ignored temporary AWS session each poll. If operator credentials
expire, refresh that file; AWS jobs retain their own IAM credentials and continue.

Do not relaunch tasks blindly. Read `launch.json`, current manifests, and logs.
A failed partial bronze needs a fresh snapshot ID; a completed bronze permits a
silver-only retry. Downloading the other full datasets is outside this request.

### 2026-12-03 — Two verified; contrastive silver memory recovery

VFTTS and MLLM are independently verified complete. Contrastive completed
352,672 bronze records, then dbt exhausted its shared 2-GB DuckDB budget.
Commit `68ec1d2` raises that budget to 8 GB within the existing 16-GiB task;
all 24 pipeline tests, repository quality checks, and isolated ciab-devenv
HTTP/MinIO validation passed. Terraform changed only the task definition,
publishing `crux-analysis:5` with immutable image digest
`sha256:247f37d7003dc661915ba80c554d6a0e5abbc15f7aa3c6eeeabaf2eddfbab75b`.

At 22:12:03 UTC, submitted contrastive's silver-only retry as task
`99155c9fc013442f89d1504e14798a79`, reusing unchanged bronze object versions.
The monitor preserves the original attempt and permits at most one such retry
per run, only for a confirmed original-release DuckDB OOM with completed bronze
and no completed silver. Other running exports are untouched. TabPFN is in
silver; forecasting and VLM-PA are still archiving bronze. Completion remains
pending for four runs; do not mark this work item complete yet.

### 2026-12-03 — Three verified; contrastive task memory increased

TabPFN is complete and independently verified (397,421 observations), bringing
the batch to three verified runs. Forecasting archived all 723,282 source rows
and is finalizing bronze. VLM-PA has archived 742,000 of 788,343 rows (94.1%).

Contrastive's 8-GB DuckDB retry failed during `stg_langfuse`; ECS explicitly
reported `OutOfMemoryError: container killed due to memory usage` for the
16-GiB task. This is a separate total-task limit, beyond DuckDB's own budget.
Bronze's Parquet footer shows 1,411 row groups, maximum 0.06 GiB uncompressed,
and 15.69 GiB total uncompressed; no single oversized source row group was found.

At 23:12 UTC, submitted task `66b4e70a703c49589171503e9a3fd826` using the same
tested task definition/image with an explicit 30-GiB Fargate memory override
and the existing 8-GB DuckDB budget. This retry runs silver only; original
bronze object versions were checked unchanged first. Both failed task receipts
remain in `launch.json` attempt history. The remaining jobs' one-time memory
recovery also uses 30 GiB if triggered. Three runs remain incomplete.

### 2026-12-04 — Five verified; all bronze complete; durations recorded

Contrastive and forecasting finished silver on 30-GiB tasks. Independent S3
readback passed for both, including 352,672 and 723,282 winning revisions,
all references, 35 dbt outcomes, artifact sizes, and unchanged bronze versions.
Five of six runs are now independently verified; all six have complete bronze.

VLM-PA finished bronze but its original 16-GiB task hit an ECS-confirmed
`OutOfMemoryError`. Recovered that diagnostic from the versioned S3 progress
record after ECS pruned the task. At 15:34:35 UTC, submitted silver-only recovery
task `a89ff19ea77249ebba4bd47b2ae83780` with 30 GiB; it reached RUNNING at
15:35:06 UTC. Its completed bronze object versions remain unchanged.
The monitor now recognizes both DuckDB and ECS memory failures and preserves
cached failure reasons after ECS task records expire. No completed run was rerun.

Measured stage durations are in `analysis/six-run-pipeline-durations.md`, with
JSON/Markdown mirrored to private S3 batch tracking. Bronze includes startup,
inventory, extraction, and validation; silver includes verification, dbt,
packaging, and publication. Retry waiting and post-publication readback are
excluded. Historical VFTTS submission times were confirmed through CloudTrail.

### 2026-12-04 — All six complete and independently verified

VLM-PA's silver-only retry exited zero and published 788,343 observations at
16:41:29 UTC. Its successful retry took 4,013.55 seconds (1 hour 7 minutes,
rounded), including task startup, bronze input verification, dbt, packaging,
and publication. Independent readback passed for all winning revisions,
source hash multiset, dimension/payload references, 10,724,115 tag assignments,
all 35 dbt outcomes, eleven artifact sizes, and the unchanged bronze version.

The batch is complete: six bronze/silver datasets, 2,636,512 observations total.
Every source fidelity check passed. The selected full snapshots contained no
duplicate observation identities, so silver observation counts equal bronze
counts. Deduplication behavior remains covered by the miniature regression cases.

Final reports: `analysis/six-run-pipeline-progress.md` and
`analysis/six-run-pipeline-durations.md`. Completion receipts, verification,
durations, and dashboards are mirrored to private S3 at
`s3://crux-analysis-881004720495-us-east-1/runs/_batches/six-runs-20261203-a/`.
`completion.json` lists all six DuckDB keys, sizes, expected SHA-256 hashes,
counts, and durations. Independent batch readback checked artifact sizes;
it did not download and rehash the six full databases.

All six `silver/v3/analysis.duckdb` objects are ready to download. VFTTS uses
`full-20261202-a`; the other five use `full-20261203-a`. The six databases total
220.57 GB. The finished polling monitor has stopped; no verification processes
remain running. Existing AWS infrastructure is retained for future pipeline runs.
The pipeline README now records the required 30-GiB overrides for large silver
builds, separately from DuckDB's 8-GB budget and the 16-GiB default task size.
