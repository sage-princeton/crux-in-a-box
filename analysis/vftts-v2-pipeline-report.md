# vftts-v2 pipeline execution

**Status:** AWS 11- and 500-observation runs passed; full dataset task running.
**Scope:** milestones 1.1, 1.2, and 2. Source: CRUX project
`cmtt04tkw03sgad0d26k5qm9d`; environment or session `vftts-v2`.

| Run | Source interval (UTC, end exclusive) | Bronze | Silver | Result |
| --- | --- | --- | --- | --- |
| `poc-20261202-a` | Nov 25, 23:44–23:46 | 11 | 11 | Passed; zero duplicate IDs |
| `mini-500-20261202-a` | Nov 25, 23:13:11.830 → Dec 2, 02:30 | 500 | 500 | Passed; zero duplicate IDs |
| `full-20261202-a` | 2020-01-01 → 2026-12-02 02:30 | Pending | Pending | Running |

Artifacts: `s3://crux-analysis-881004720495-us-east-1/runs/vftts-v2/`, with
the snapshot name above followed by `bronze/manifest.json` or
`silver/manifest.json`. The [pipeline guide](pipeline/README.md) describes every
artifact and the launch/monitoring commands.

Thin-slice verification passed independent source inventories and Metrics count,
source/Parquet payload hash multisets, and a separate readback comparing exact
HTTP page hashes and observations against S3 Parquet. The task exited zero.
Full-run completion requires the same built-in coverage and fidelity checks.

The 500-observation task completed in **49.88 seconds** on a 1-vCPU/4-GiB runtime
override, using the same deployed image and stages while the full task continued.
Its interval was independently counted before launch; bronze contains every
observation in that interval. Separate S3 readback verified all raw-page hashes,
bronze payload equality, and silver's exact winning revisions. No duplicate
observation IDs were present, so all 500 remained in silver.

At 03:10 UTC, the full export had archived 14,250 records at approximately 50
observations/second. Provisional completion ETA: **04:25–04:50 UTC** (10:25–10:50
p.m. Central on Dec 1), including an unmeasured allowance for loading and full
verification. Payload sizes vary; this is an estimate, not a completion claim.

## Deployed resources

- AWS account `881004720495`, region `us-east-1`; 20 resources managed by Terraform.
- Artifact bucket above; locked/encrypted/versioned state at
  `s3://crux-analysis-state-881004720495-us-east-1/analysis/terraform.tfstate`.
- ECR/ECS `crux-analysis`; on-demand ARM64 Fargate, 4 vCPU, 16 GiB RAM,
  200 GiB scratch; existing public subnet, no inbound access.
- CloudWatch `/ecs/crux-analysis`, 30-day retention; SSM `/crux/system/env` read
  only at task runtime. No credentials in Terraform or the container.
- Image revision `d3345fb`; pinned digest
  `sha256:da4df0ae7f1ea985933c09d6c970c68bbe36569f916c202a5e8df76fe8c252ee`.
- Proof task: `df2234ea1b2f4cdea83b4e82b4eaa288`.
  500-observation task: `f54a438373474a219b3bfcb2947c1334`.
  Full task: `03e31b896d2849b5952b3c60b4b12edc`.

## Validation and limits

Repository tests: **901 passed, 129 subtests passed**; excluded the unrelated
untracked `ciab-devenv/` checkout from collection. Repository quality wrapper
passed formatting, lint, typing, documentation, shell/workflow, and complexity
checks. Terraform validated and plans were checked before each apply.

Local storage integration used the committed production components (`8480267`),
a local HTTP source fixture, and ciab-devenv's real MinIO with SSE-S3. It preserved
three bronze occurrences and selected two silver observations, removing one
duplicate revision. The check took 9.61 seconds; no model or live source was used.
The generic devenv doctor was unavailable because no Ubuntu agent machine was
provisioned. Storage was exercised directly and all named containers stopped.

Bronze is 1:1 with selected public API observations, with all ten field groups and
explicit metadata expansion; it also archives the exact response pages. It does
not export separately managed Langfuse objects such as datasets or scores.
Silver deduplicates observation identities in one completed snapshot. Distinct
retry IDs and repeated conversation content remain. Incremental snapshot merging,
workflow retries/resume, Step Functions, and Dagster remain deferred. Tasks stop
on completion; storage, images, and retained logs remain provisioned.
