# Langfuse bronze and silver

Run the pipeline on AWS Fargate with a run slug, snapshot ID, and fixed time
interval. Terraform provisions private versioned S3 storage, ECR, ECS, IAM, and
CloudWatch in `us-east-1`, reusing the existing CRUX public subnet. Tasks have no
inbound access and retrieve Langfuse credentials from `/crux/system/env` in SSM.

Bronze stores every observation returned by the CRUX public observations API,
including duplicate occurrences. Each Parquet row contains the complete original
observation in `source_json`, its SHA-256, an occurrence ordinal, and query indexes.
All ten API field groups and every discovered metadata key are requested. Original
HTTP page bytes are also archived as gzip JSON. Inputs and outputs remain in their
original representation. This archives API observations, not private Langfuse
database tables or separately managed objects such as scores and datasets.

The selection includes observations matching the run's environment **or** session,
including empty session IDs. Export completion requires equal independent source
inventories before and after extraction, agreement with the Metrics count, and
equal source/Parquet payload hash multisets. A changing source fails verification.
Only a completed `bronze/manifest.json` authorizes downstream processing.

Silver uses DuckDB over those Parquet files to select the newest `updatedAt` for
each `(projectId, observation.id)`. Hash and occurrence ordinal break ties.
Distinct observation IDs remain distinct, including retries. Payloads and bronze
files stay unchanged. This deduplicates a complete snapshot; merging incremental
snapshots and semantic deduplication of conversation content are deferred.
Silver targets 64 MB Parquet row groups and allows row reordering so large source
payloads do not require buffering an entire default row group in memory.

dbt Core and dbt-duckdb own the silver v3 transformation graph and data tests.
DuckDB shares an 8-GB memory budget across the two dbt threads and when packaging
output. This does not cap Python, Arrow, or the entire task. The default Fargate
task has 16 GiB; the full contrastive, forecasting, and VLM-PA silver builds needed
a 30-GiB task memory override (`memory: "30720"`). These overrides are recorded in
the batch launch receipts. A failed silver build can reuse completed bronze with
the `dedupe` stage; no new extraction is needed.
One bounded Python model preserves typed JSON values and identities; SQL models
own revision selection, facts, dimensions, units, costs, and relationships.
`stg_langfuse` is the single 1:1 bronze model. Silver models use `int_` prefixes.
The portable database includes `stg_langfuse` and these eight physical tables:

| Table | Grain and contents |
| --- | --- |
| `int_observations` | One winning observation; facts, usage, metrics, USD costs, dimension/value references, and `_bronze_object_key`, `_source_row`, `_source_sha256`. |
| `int_traces` | Trace name/release and selected-observation bounds/counts. |
| `int_sessions` | Nonempty session identity and selected bounds/counts. |
| `int_models` | Matched model identity and name, excluding request-specific parameters. |
| `int_tools` | Unique tool definitions, schemas, descriptions, and options; tool calls remain observations. |
| `int_payloads` | Content-addressed original IO, normalized request configuration, and captured pricing snapshots. |
| `int_tags` | Distinct namespaced typed tag values. |
| `int_tag_assignments` | Source-scoped entity/tag relationships; native Langfuse tags attach to traces. |

Observation timestamps use timezone-aware columns. `latency_seconds` and
`time_to_first_token_seconds` use seconds; monetary amounts use `*_cost_usd`.
Reported costs, including zero, take precedence. Calculations use captured
category costs or sufficient historical prices; unknown costs remain null.
Payload IDs and presence flags distinguish missing fields from explicit nulls.
Original unprojected fields are recoverable through bronze provenance.
Publication requires a successful dbt build and data tests; dbt manifest and run
results accompany the artifacts. Request parameters remain separate from model
identity. Native source IO strings remain opaque.
The database uses the DuckDB v1.1 storage format for older client compatibility.

## Develop

Use Python 3.12 from the repository root:

```sh
python3.12 -m venv analysis/pipeline/.venv
analysis/pipeline/.venv/bin/pip install -r analysis/pipeline/requirements-dev.txt
RUNTIME__DLTHUB_TELEMETRY=false analysis/pipeline/.venv/bin/python -m pytest analysis/pipeline/tests -q
analysis/pipeline/.venv/bin/ruff check analysis/pipeline analysis/launch_pipeline.py
analysis/pipeline/.venv/bin/mypy analysis/pipeline analysis/launch_pipeline.py
```

The tests use real dlt, Arrow, Parquet, and DuckDB with isolated HTTP/storage
substitutes. No production credentials are needed. The Docker image uses the
pinned runtime dependencies in `requirements.txt`.

## Provision and publish

Authenticate to AWS account `881004720495` using your normal operator profile.
Terraform >=1.10 and Docker are required. Bootstrap storage once:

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

State is encrypted and versioned with S3 locking. Subsequent checkouts copy the
same backend template and run `init` with the backend arguments above, omitting
`-migrate-state -force-copy`. Secret values never pass through Terraform.

Build an ARM64 image, push it to the Terraform `configuration.repository_url`
output, and retrieve its ECR image digest. Use a unique tag for each build; tags
are immutable. Authenticate Docker with `aws ecr get-login-password` through
`docker login --password-stdin`.

```sh
docker build --platform linux/arm64 -t "$PIPELINE_IMAGE" analysis/pipeline
docker push "$PIPELINE_IMAGE"
terraform -chdir=analysis/terraform plan -var="image_digest=$PIPELINE_DIGEST" -out=release.tfplan
terraform -chdir=analysis/terraform apply release.tfplan
```

Set `PIPELINE_IMAGE` to the repository URL plus your unique tag, and
`PIPELINE_DIGEST` to its `sha256:...` digest. Keep supplying the digest in later
plans, or save it in the ignored `analysis/terraform/release.tfvars.json` and use
`-var-file=release.tfvars.json`.

## Run and inspect

```sh
analysis/pipeline/.venv/bin/python -m analysis.launch_pipeline all \
  --run-slug vftts-v2 --snapshot UNIQUE-SNAPSHOT \
  --from-time 2020-01-01T00:00:00Z --to-time FIXED-UTC-TIMESTAMP
```

The launcher prints the task ARN, log group, and S3 artifact prefix. Monitor the
task with `aws ecs describe-tasks` using the Terraform cluster output, and logs
with `aws logs tail /ecs/crux-analysis --follow`. Require container exit code zero
and completed bronze/silver manifests. Stage choices are `export`, `dedupe`, and
`all`; `dedupe` reads an existing completed bronze snapshot.

Artifacts live at `s3://BUCKET/runs/RUN/SNAPSHOT/`:

| Path | Contents |
| --- | --- |
| `bronze/source_pages/` | Exact original HTTP page responses, gzip compressed |
| `bronze/source/observations/` | Source observations in Parquet |
| `bronze/manifest.json` | Coverage, checksums, source selection, and file inventory |
| `silver/v3/int_*.parquet` | Eight normalized silver tables |
| `silver/v3/analysis.duckdb` | One bronze and eight silver physical tables |
| `silver/v3/dbt_{manifest,run_results}.json` | Compiled dbt graph and model/test outcomes |
| `silver/manifest.json` | Authoritative schema version, table counts/keys/checksums, database, and bronze lineage |

Run `dedupe` against an existing completed bronze snapshot to build these tables
without contacting Langfuse. Schema v3 writes a separate generation and publishes
the completion manifest after every file is ready. Repeating the completed v3
transformation reuses its artifacts after verifying bronze. Earlier artifacts
may remain in the snapshot; follow the current manifest's table keys.

Repeating an identical launch is idempotent through the ECS client token. A
completed export can be read again; a failed partial export requires a new
snapshot ID. HTTP and AWS SDK requests have built-in transient retries, but
workflow retries/resume and scheduling remain backlog work. Tasks stop after
completion; storage, registry images, and retained logs remain provisioned.
