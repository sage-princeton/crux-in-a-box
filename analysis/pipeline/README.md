# Langfuse → S3 pipeline

Export a CRUX run from Langfuse, then build tables for analysis:

1. **Bronze export:** original observations and HTTP responses, preserved 1:1.
2. **Silver dedupe:** dbt builds the Silver v3 tables from verified Bronze.
3. **Silver v2 enrichment:** dbt builds and validates the enriched relations, then the job publishes one DuckDB file to the separate v2 bucket.

Jobs run on AWS Fargate and write to private S3 storage. All commands below run
from the repository root.

## Local checks

Use Python 3.12. No AWS or Langfuse credentials are needed for these tests.

```sh
python3.12 -m venv analysis/pipeline/.venv
analysis/pipeline/.venv/bin/pip install -r analysis/pipeline/requirements-dev.txt
analysis/pipeline/.venv/bin/python -m pytest analysis/pipeline/tests -q
```

CI also runs a phase 2 smoke-test step: one dbt SQL check for each of the nine
published relations. It builds a three-row synthetic Bronze fixture once, then
checks revision selection, dimensions, payloads, and tag assignments. Phase 3
enrichment tests run its dbt project against a synthetic Silver snapshot.

To run only those checks:

```sh
analysis/pipeline/.venv/bin/python -m pytest analysis/pipeline/tests/test_dbt_smoke.py -v
```

The fixture enables `CRUX_DBT_SMOKE_TESTS` temporarily. These fixture-specific
checks are disabled for ordinary jobs, where optional tables can be empty.

The Terraform tests check the bucket access policies against a simulated AWS
provider, so they also need no credentials:

```sh
terraform -chdir=analysis/terraform init -backend=false
terraform -chdir=analysis/terraform test
```

## Run a job on AWS

Authenticate to account `881004720495` in `us-east-1`. The launcher reads the
deployment settings from Terraform outputs in `analysis/terraform/`; see
[Deployment](#deployment) for initial setup.

Replace the run slug and choose a unique snapshot ID:

```sh
analysis/pipeline/.venv/bin/python -m analysis.launch_pipeline all \
  --run-slug vftts-v2 --snapshot UNIQUE-SNAPSHOT \
  --from-time 2020-01-01T00:00:00Z --to-time 2026-12-03T17:00:00Z
```

| Phase | Alias | Action |
| --- | --- | --- |
| `1` | `export` | Export and verify Bronze |
| `2` | `dedupe` | Build Silver v3 from an existing completed Bronze snapshot |
| `3` | `enrich` | Read completed Silver v3 and publish threads and turns to the v2 bucket |
| — | `all` | Run phases 1 and 2; launch phase 3 separately under its own task role |

Times are UTC; the start is inclusive and the end is exclusive. `--from-time`
defaults to `2020-01-01T00:00:00Z`; `--to-time` is required except for phase 3.
A run matches its Langfuse environment **or** session ID, including environment
matches with empty session IDs.

The launcher prints the task ARN, cluster, log group, and S3 location. Inspect the
task with `aws ecs describe-tasks` and follow logs with
`aws logs tail /ecs/crux-analysis --follow`. A stage succeeds only when its task
exits zero and its output is present: a completion manifest for phases 1 and 2,
or the DuckDB file for phase 3.

## Outputs

Files live under `s3://BUCKET/runs/RUN/SNAPSHOT/`:

| Path | Contents |
| --- | --- |
| `bronze/source_pages/` | Exact HTTP responses, gzip compressed |
| `bronze/source/observations/` | Original observation JSON inside Parquet |
| `bronze/manifest.json` | Source selection, file inventory, and fidelity checks |
| `silver/v3/int_*.parquet` | Eight silver tables |
| `silver/v3/analysis.duckdb` | Bronze and silver as nine physical tables |
| `silver/v3/dbt_{manifest,run_results}.json` | dbt models and test results |
| `silver/manifest.json` | Authoritative table keys, counts, checksums, and bronze lineage |

The DuckDB file contains:

| Table | Contents |
| --- | --- |
| `stg_langfuse` | Every original observation occurrence, including older revisions |
| `int_observations` | Latest revision per project/observation ID; metrics and references |
| `int_traces` | Trace name, release, and selected-observation counts and time bounds |
| `int_sessions` | Session identity, counts, and time bounds |
| `int_models` | Model identity and name |
| `int_tools` | Tool definitions and schemas; calls remain observations |
| `int_payloads` | Original inputs/outputs, request configuration, and captured prices |
| `int_tags` | Distinct metadata and Langfuse tag values |
| `int_tag_assignments` | Links to observations or traces; native Langfuse tags attach to traces |

### Data guarantees

Bronze requests all ten observation API field groups and expands discovered
metadata keys. It preserves source JSON, hashes, and occurrence ordinals. Before
publishing, it checks source inventories before/after export, the Metrics count,
and source/Parquet payload hashes. A changing source fails verification.

Silver selects the newest `updatedAt`, breaking ties with the source hash and
occurrence ordinal. Distinct observation IDs remain distinct, including retries.
Source pointers on observations use `_bronze_object_key`, `_source_row`, and
`_source_sha256`. Input/output values retain their original types, including the
difference between missing fields and explicit nulls.

Latency and time-to-first-token use seconds. Costs use `*_cost_usd`; reported
values, including zero, take precedence. Calculations require sufficient captured
pricing; unknown costs remain null. The database uses DuckDB's v1.1 storage format
for compatibility with older clients.

Silver publication waits for a successful dbt build and all production data
tests. Follow the current manifest; earlier artifact versions may remain in S3.

## Phase 3: add threads and turns to an existing Silver snapshot

After deploying the new image and Terraform configuration, use the same run slug
and snapshot ID as the completed Silver v3 job. No Langfuse access or time range
is needed:

```sh
analysis/pipeline/.venv/bin/python -m analysis.launch_pipeline 3 \
  --run-slug RUN --snapshot EXISTING-SNAPSHOT
```

`enrich` reads the current bucket's `runs/RUN/SNAPSHOT/silver/manifest.json` and
verifies the referenced v3 DuckDB file against its size and SHA-256. It writes
only to `crux-analysis-silver-v2-ACCOUNT-REGION`. The v2 bucket name and output
version are independent of the source Silver schema version (v3).

Phase 3 publishes one standalone file named `RUN.duckdb` at the root of the v2
bucket. The snapshot ID selects the input, but is not part of the output key.
For example, the file for `mllm-misuse-full-v3` is:

```text
s3://crux-analysis-silver-v2-881004720495-us-east-1/mllm-misuse-full-v3.duckdb
```

The launcher prints the expected file URI, and the task uploads the file only
after dbt validation. Any successful publication for the same run replaces the
current object, even if it uses a different source snapshot. S3 versioning keeps
prior versions. A failed build or incomplete upload leaves the current object
in place. S3 object metadata records the source bucket, manifest and database
keys, and their SHA-256 hashes. Phase 3 does not upload a separate manifest, Parquet
files, or dbt artifacts. Existing outputs from the older v2 layout are not
removed automatically.

Phase 2 models are tagged `phase_2` in [the existing dbt project](dbt/).
[The phase 3 dbt project](dbt/phase_3_silver_v2/) projects the v2 dimensions,
builds the thread/turn tables and ordered message view, and checks observation
coverage and turn references before publication. Python stages the thread
ownership facts and duplicate-aware turn deltas, which depend on walking
ancestry and comparing requests in order. It also handles S3 transfers.

The new DuckDB retains the original relations, including `stg_langfuse`, and
adds the tables below. In v2, `int_traces` and `int_sessions` keep their original
rows, IDs, and metadata (including `coverage_scope`), but drop derived counts
and time bounds. Those summaries can be computed from `int_observations`, using
`int_thread_observations` for thread membership. Bronze exports and phase 2 dbt
artifacts stay in the source bucket and are not copied.

| Relation | Contents |
| --- | --- |
| `int_threads` | One row per identified thread, with project, thread ID, kind, and source ID |
| `int_thread_observations` | One row per observation, with thread ID, evidence anchor, and assignment reason; unresolved rows have a null thread ID |
| `int_turns` | One row per ordinary PI `response` generation, including retries and missing requests, linked by `thread_id` |
| `int_turn_items` | Message bodies keyed by a hash of their canonical JSON |
| `int_turn_tools` | Tool bodies keyed the same way |
| `int_turn_messages` | DuckDB view expanding each turn into its original message order |

Turns compare against the last usable request in the same project and session,
or in the same project and trace when the session is missing. The first usable
request is the baseline. Later deltas count retained, new, and removed message
occurrences without discarding duplicates or request order. They flag skipped
snapshots, summary and fresh-context messages, and observed PI compactions.
Non-PI responses and compaction generations are not themselves turns.

PI threads use the project and run session, falling back to the trace. SDK
delegates use the task ID when their workflow span proves ownership; without a
task ID they stay local to the agent span. Codex threads use native IDs from
observation metadata or worker usage. A coding invocation with adapter telemetry
but no native ID stays local to that invocation. Descendants use the nearest
recognized owner in the same trace: a dispatch tool remains in the caller's
thread while the worker generation and its descendants belong to the worker.

Silver cannot recover continuity across invocations without a durable ID. It
does not guess when ancestry is missing, an agent boundary is unrecognized, or
native IDs conflict. Thread membership is broader than `int_turns`: request
deltas are still PI-only, and Silver does not reconcile duplicated telemetry
or reconstruct a unified transcript.

## Deployment

Terraform >=1.10 and Docker are required. Terraform provisions S3, ECR, ECS,
IAM, and CloudWatch, reusing the CRUX public subnet. Tasks have no inbound access.
Bronze export reads Langfuse credentials from SSM at `/crux/system/env`. The
separate `enrich` task role can only read the source Silver manifest and database
and upload v2 DuckDB files; it has no SSM access. Secret values stay out of Terraform
state.

Every Terraform plan needs the local silver reader file described in
[Sharing silver datasets](#sharing-silver-datasets-with-another-aws-account).
To share with no one, give it an empty list.

For the first deployment, create storage and migrate state to encrypted,
versioned S3 with locking:

```sh
terraform -chdir=analysis/terraform init
terraform -chdir=analysis/terraform plan -out=bootstrap.tfplan
terraform -chdir=analysis/terraform apply bootstrap.tfplan
cp analysis/terraform/backend.tf.example analysis/terraform/backend.tf
terraform -chdir=analysis/terraform init -migrate-state -force-copy \
  -backend-config=bucket=crux-analysis-state-881004720495-us-east-1 \
  -backend-config=key=analysis/terraform.tfstate -backend-config=region=us-east-1 \
  -backend-config=encrypt=true -backend-config=use_lockfile=true
```

For an existing deployment, copy the backend template and run the same backend
`init` command without `-migrate-state -force-copy`.

To release code, use the Terraform `configuration.repository_url` output for the
ECR repository. Authenticate with `aws ecr get-login-password` piped to
`docker login --username AWS --password-stdin REGISTRY`. Set `PIPELINE_IMAGE`
to the repository URL plus a unique tag; ECR tags are immutable.

```sh
docker build --platform linux/arm64 -t "$PIPELINE_IMAGE" analysis/pipeline
docker push "$PIPELINE_IMAGE"
```

Retrieve the pushed image's `sha256:...` digest and set `PIPELINE_DIGEST`, then:

```sh
terraform -chdir=analysis/terraform plan -var="image_digest=$PIPELINE_DIGEST" -out=release.tfplan
terraform -chdir=analysis/terraform apply release.tfplan
```

Keep supplying that digest in later plans, or save it in the ignored
`analysis/terraform/release.tfvars.json` and use `-var-file=release.tfvars.json`.
Leaving the digest out removes the job definitions.

### Sharing silver datasets with another AWS account

People in other AWS accounts can read Silver v3 and Silver v2 datasets through
an IAM role in their own account. Role ARNs stay out of the repository: list them
in a local file that git ignores, then run the release `plan` and `apply` above.

```sh
cp analysis/terraform/silver_readers.auto.tfvars.json.example \
  analysis/terraform/silver_readers.auto.tfvars.json
```

Replace the example ARN with the real ones, or use `[]` to share with no one.
Terraform loads this file automatically. Plans stop with an error when it is
missing, so a release run elsewhere can't silently remove access. Keep the file
wherever you run releases. Plan output hides the two silver bucket policies so
the ARNs aren't printed; review them with `terraform show -json PLANFILE`.

Each listed role can:

- in the Silver v3 bucket (`crux-analysis-ACCOUNT-REGION`), list file names
  under `runs/`, including bronze file names, and download files under
  `runs/RUN/SNAPSHOT/silver/`, but not bronze files; and
- in the Silver v2 bucket (`crux-analysis-silver-v2-ACCOUNT-REGION`), list and
  download everything. That bucket holds only Silver v2 output, including the
  phase 3 `RUN.duckdb` files.

The role must already exist when you apply, or AWS rejects the policy. Its own
account must also allow it `s3:ListBucket` on each bucket and `s3:GetObject` on
the files above, since cross-account access needs permission on both sides.
Silver files use standard S3 encryption, so readers need no key permissions.
Downloads leaving `us-east-1` add transfer charges to this account.

## Memory and recovery

The default task has 4 vCPUs, 16 GiB RAM, and 200 GiB scratch space. DuckDB uses
an 8-GB budget; Python and Arrow need additional memory. Large contrastive,
forecasting, and VLM-PA silver builds needed a 30-GiB ECS task override
(`memory: "30720"`), supplied outside the launcher.

If silver fails, rerun `dedupe` against the completed bronze snapshot. If bronze
fails partway through, choose a new snapshot ID. Repeating a completed v3
transformation verifies bronze and reuses the published silver artifacts.
Identical task submissions use the same ECS client token.

Tasks stop on completion; storage, registry images, and retained logs remain.
HTTP/AWS requests retry transient errors. Scheduling, workflow retries,
incremental snapshot merging, and semantic deduplication remain follow-up work.
Bronze covers the public observations API; scores, datasets, and private Langfuse
database tables are outside this export.
