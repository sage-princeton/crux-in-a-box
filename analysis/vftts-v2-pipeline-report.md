# vftts-v2 pipeline execution

**Status:** full bronze verified; dbt silver verified on the 500-row sample and downloaded. Full silver retry running.

Full retry was last observed RUNNING. Operator credentials subsequently expired;
final status and independent readback await refreshed AWS access. The task uses
its own IAM role and can continue independently.

| Snapshot | Bronze | Silver | Result |
| --- | ---: | ---: | --- |
| `poc-20261202-a` | 11 | 11 | Passed |
| `mini-500-20261202-a` | 500 | 500 | Passed, dbt v3; no duplicate IDs |
| `full-20261202-a` | 187,413 | Pending | Bronze complete; original silver ran out of memory; dbt retry running |

Source: CRUX project `cmtt04tkw03sgad0d26k5qm9d`; environment **or** session `vftts-v2`. Full selection ends at **2026-12-02 02:30 UTC**, exclusive. Bronze includes all ten observation API field groups, expanded metadata, original JSON in Parquet, and exact gzip HTTP pages. Before/after source inventories, Metrics counts, and source/Parquet hash multisets agree. Full bronze completed at 04:41:29 UTC; its Parquet is 4.24 GB. Silver retries reuse it.

## Downloaded sample

[Open the database](clean-room/mini-500-20261202-a/silver/v3/analysis.duckdb). Eight silver Parquets and dbt manifest/run results accompany it. Original bronze and previous silver generations are retained.

| Physical table | Rows |
| --- | ---: |
| `stg_langfuse` | 500 |
| `int_observations` | 500 |
| `int_traces` | 2 |
| `int_sessions` | 1 |
| `int_models` | 2 |
| `int_tools` | 7 |
| `int_payloads` | 646 |
| `int_tags` | 240 |
| `int_tag_assignments` | 7,049 |

`stg_langfuse` preserves every original occurrence. Deduplication begins in `int_observation_revisions`. Tool calls remain observations; tools owns definitions. Trace/model attributes belong to their dimensions. Typed IO, configuration, and captured prices use payload references; residual source metadata uses tag assignments. Silver provenance starts with `_`. Latency/TTFT use seconds; decimal `*_cost_usd` preserves reported zero and leaves unsupported calculations null.

AWS sample task exited zero and all **35 dbt steps passed**. Independent readback verified exact IO for 500 observations, all raw bronze staging rows, eleven artifact SHA-256 hashes, and nine unchanged bronze object versions. All eleven downloaded files match S3 byte for byte. DuckDB **1.1.3** opens the downloaded database.

## AWS and validation

- Account `881004720495`, region `us-east-1`; 20 Terraform-managed resources.
- Artifacts: `s3://crux-analysis-881004720495-us-east-1/runs/vftts-v2/SNAPSHOT/`. Follow `bronze/manifest.json` and `silver/manifest.json` for current keys.
- Encrypted/versioned/locked state: `s3://crux-analysis-state-881004720495-us-east-1/analysis/terraform.tfstate`.
- ECR/ECS `crux-analysis`; ARM64 Fargate, 4 vCPU/16 GiB/200 GiB scratch. Sample override: 1 vCPU/4 GiB. CloudWatch `/ecs/crux-analysis`; SSM credentials read only when extraction needs them. No inbound access.
- Deployed revision `510a342`, task definition 4, digest `sha256:f2bc2f08eb65c66fd3fa782ea01184b7d0247d3890c4499b7af97c9cb59887df`.
- Sample v3 task: `837fda95125f4aca84721eeac378d0cf`. Full silver retry: `d5a113bf60364459a88453b978cc1788`, started 04:54:47 UTC. Original full task: `03e31b896d2849b5952b3c60b4b12edc`.
- **914 repository tests and 129 subtests pass**; complete quality wrapper passes. Local ciab-devenv HTTP/MinIO integration at `510a342` preserved three bronze occurrences and selected two silver observations (7.52 seconds); containers stopped afterward.

Bronze covers selected public API observations; separately managed datasets and scores are outside scope. Silver selects revisions within one snapshot, retaining distinct retry IDs. Incremental merges, semantic content deduplication, workflow retries/resume, Step Functions, and Dagster remain deferred. Previous silver generations remain available after a failed dbt build. See the [pipeline guide](pipeline/README.md).
