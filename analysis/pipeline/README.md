# Langfuse → S3 pipeline

Export a CRUX run from Langfuse, then build tables for analysis:

- **Bronze:** original observations and HTTP responses, preserved 1:1.
- **Silver:** deduplicated observations and related tables, built with dbt and DuckDB.

Jobs run on AWS Fargate and write to private S3 storage. All commands below run
from the repository root.

## Local checks

Use Python 3.12. No AWS or Langfuse credentials are needed for these tests.

```sh
python3.12 -m venv analysis/pipeline/.venv
analysis/pipeline/.venv/bin/pip install -r analysis/pipeline/requirements-dev.txt
analysis/pipeline/.venv/bin/python -m pytest analysis/pipeline/tests -q
```

CI also runs an explicit smoke-test step: one dbt SQL check for each of the nine
published tables. It builds a three-row synthetic bronze fixture once, then
checks revision selection, dimensions, payloads, and tag assignments.

To run only those checks:

```sh
analysis/pipeline/.venv/bin/python -m pytest analysis/pipeline/tests/test_dbt_smoke.py -v
```

The fixture enables `CRUX_DBT_SMOKE_TESTS` temporarily. These fixture-specific
checks are disabled for ordinary jobs, where optional tables can be empty.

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

| Stage | Action |
| --- | --- |
| `export` | Export and verify bronze |
| `dedupe` | Build silver from an existing completed bronze snapshot |
| `all` | Run both stages |

Times are UTC; the start is inclusive and the end is exclusive. `--from-time`
defaults to `2020-01-01T00:00:00Z`; `--to-time` is required. A run matches its
Langfuse environment **or** session ID, including environment matches with empty
session IDs.

The launcher prints the task ARN, cluster, log group, and S3 location. Inspect the
task with `aws ecs describe-tasks` and follow logs with
`aws logs tail /ecs/crux-analysis --follow`. A stage succeeds only when its task
exits zero and its completion manifest is present.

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

## Deployment

Terraform >=1.10 and Docker are required. Terraform provisions S3, ECR, ECS,
IAM, and CloudWatch, reusing the CRUX public subnet. Tasks have no inbound access
and read Langfuse credentials from SSM at `/crux/system/env`. Secret values stay
out of Terraform state.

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

## Build the shared log windows (offline)

After Silver finishes, read its immutable `analysis.duckdb` and write the window
inventory to a separate, private DuckDB. This stage does not use a model, an API
key, or AWS credentials. Full-snapshot processing belongs on the AWS pipeline
worker; the command below is also suitable for a small local fixture.

```sh
umask 077
python -m analysis.pipeline.window_inventory --silver analysis.duckdb --snapshot run-1 --db windows.duckdb
```

The pipeline image includes the pinned `o200k_base` vocabulary. For a local
installation, preload it once while online with
`python -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'` before disconnecting.
The builder orders observations chronologically and makes 250,000-token windows
with 25,000 tokens of overlap. It keeps a shorter final window only if it adds
new tokens. Repeating the command reuses the saved windows; a different Silver
file under the same snapshot name is rejected.

Query `int_windows` for one row per shared window. `window_id`, `ordinal`,
`token_start` (inclusive) and `token_end` (exclusive) locate it. `source_map`
links visible UTF-8 bytes back to the original payloads in Silver. A new
inventory stores those pointers and render metadata, not a second copy of each
window's log text. Keep the immutable Silver file available when submitting and
when polling for citation checks. Old inventories with saved text remain readable.
Treat both databases and exports as private.

To choose a research run and rubric or preview the JSON output instructions without
calling a model, see the [research scan prompt catalog](scan_catalog/README.md).

## Sliding-window scanner

For the 50-observation test using separate submission, webhook, and processing jobs, see the
[three-phase local pilot](phases/README.md). It uses one portable container image and ngrok
for signed batch notifications. Only submission starts paid inference.

Point the scanner at the same database and snapshot ID used by the offline stage.
`plan` reuses `int_windows` (or builds it if needed), then creates one work row
per window, model and prompt in `int_scan_requests`. `int_scan_windows` is the
read-only legacy name for requests, not the window inventory. Use one writer at a time.

```sh
python -m analysis.pipeline.scan --database windows.duckdb plan \
  --silver analysis.duckdb --snapshot run-1 --prompts analysis/pipeline/scan_prompts
python -m analysis.pipeline.scan --database windows.duckdb submit \
  --snapshot run-1 --max-items 12 --allow-log-egress
python -m analysis.pipeline.scan --database windows.duckdb poll --snapshot run-1
python -m analysis.pipeline.scan --database windows.duckdb export --output scanner-parquet
```

`plan` is offline. Use `plan --run RUN` to select a run from the prompt catalog.
It plans all five rubrics unless you pass `--rubric RUBRIC`. Use `plan --help`
to list the available runs and rubrics. To provide private paper context, pass
`--paper /path/to/private.toml` with `--run`; don't commit the file. The rendered
paper context is stored in the scanner database and sent with the prompt at
dispatch, so include it when reviewing egress.

Use `--prompts` for an approved custom Markdown directory in the legacy format.
The bundled legacy prompts are examples. Existing queued work and batch results
keep their original response format. `dispatch` sends exact log text to OpenRouter. Review
that text and obtain egress approval before setting `--allow-log-egress`. Both
`dispatch` and `poll` require `OPENROUTER_API_KEY`. Keep the database and exports
private; they may contain source text, quotes, and responses.

`submit` uses the [native Batch API](https://openrouter.ai/docs/batch-quickstart)
for Sonnet and Sol. Neon is paused: no new Neon submissions, including queued
items in older journals. `poll` can still finish already acknowledged Neon jobs.
Each job packs consecutive requests for one model up to OpenRouter's **200 MB**
limit, measured from the exact UTF-8 JSON sent, including the envelope. There is
no fixed 40-request cap. OpenRouter's request-count limits vary by provider and
account: if a POST is definitively rejected with HTTP 413, the scanner halves it
and submits smaller jobs. A rejected singleton fails without another attempt.
`submit` selects all eligible queued work by default; pass `--max-items` to limit
the **whole invocation**, not each job. `dispatch` is an alias for `submit`.
Provider execution is asynchronous. Run
`poll` against the same database to fetch the saved receipts; it never submits work.
`int_scan_batches` tracks one POST, and `int_scan_batch_items` lists the request
attempts it contains. Responses may be out of order: each must match an expected
`custom_id` before it is used. Use `scan_batch_usage` for total batch charges;
don't add those charges to item costs. A POST rejected with HTTP 429 can be retried by running `dispatch` again
after backoff. A lost acknowledgement is **not** permission to resend. Old sync
runs stay in their journals: replanning does not convert or duplicate them, and
native dispatch leaves their queued sync items alone.

There is no local dollar ceiling. `--max-items` limits the number of requests,
not the bill. Actual costs are recorded from receipts; historical reservations are
not charges and do not block submissions. Repeat `poll` until submitted jobs are terminal. An attempt left
in `dispatching` is ambiguous: reconcile it with the provider before any manual
retry. Export to a new directory. Use `gold_scan_events` for exact citation-range
grouping; Silver keeps every finding and its review state.

### Full-snapshot scanner on AWS

Use the dedicated Fargate task for full snapshots. `analysis.launch_pipeline all`
still stops after Silver; it never authorizes inference. Deploy the pipeline image
and scanner task definition first. Supply a completed Silver snapshot, the
[private paper TOML](scan_catalog/README.md) at `runs/RUN/SNAPSHOT/scanner/input/paper.toml`,
and a raw OpenRouter key in the SSM SecureString `/crux/analysis/openrouter`.
Only submit and poll read the key. Don't pass secrets or paper text on the command line.

```sh
python -m analysis.launch_scanner plan --launch-id plan-1 --run-slug RUN --snapshot SNAPSHOT --catalog-run vftts
# Only after reviewing and approving egress of the window and prompt text:
python -m analysis.launch_scanner submit --launch-id canary-1 --run-slug RUN --snapshot SNAPSHOT --allow-log-egress --max-items 10
python -m analysis.launch_scanner poll --launch-id poll-1 --run-slug RUN --snapshot SNAPSHOT
python -m analysis.launch_scanner export --launch-id export-1 --run-slug RUN --snapshot SNAPSHOT
```

Wait for each ECS task to exit before launching another stage. Reuse a launch ID
to retry the **same ECS launch**; use a fresh one for a new poll or tranche. Plan
seals the source and prompt versions without submitting anything. The worker
checkpoints before every provider POST and after receiving the outcome. A lost
receipt holds those requests; another submit handles only queued requests.
Polling is GET-only. There is no always-on scheduler.

The export task runs scanner-specific dbt checks and prints the immutable
`runs/RUN/SNAPSHOT/scanner/v1/exports/ID/manifest.json` key. Its `checkpoint.key`
points to the private DuckDB; `tables` points to the Parquet files. Inspect
`coverage` even for a terminal run: failed or quarantined results are not clean
findings. Keep the snapshot objects referenced by exports. Checkpoint uploads
and retained versions consume storage; plan retention before a full run.

The writer lock in `scanner/v1/writer.json` has no automatic expiry. If held
after an interruption, stop other launches, **prove the old task is stopped**,
and inspect the latest checkpoint and ambiguous submissions. Only an operator
may then conditionally replace that exact lock with `{"state":"idle","nonce":"<fresh UUID hex>"}`
using its current ETag as `If-Match` and AES256 encryption. Stop on a conflict
or uncertain response. Never delete, expire, or overwrite the lock unconditionally.
