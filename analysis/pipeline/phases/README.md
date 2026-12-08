# Run the scanner in three containers

The same OCI image runs each phase. Submission creates paid OpenRouter jobs;
the webhook records signed completion notices; processing fetches and validates
receipts and exports the journal. Starting the webhook does not start either job.

| Service | Private bind mounts | Provider credential |
| --- | --- | --- |
| `phase1_submit` | Input read-only; journal writable | `OPENROUTER_PHASE1_API_KEY`, submit only |
| `phase2_webhook` | Event storage writable; no input or journal | `OPENROUTER_WEBHOOK_SECRET`, no router key |
| `phase3_process` | Input read-only; journal, event storage, and export writable | `OPENROUTER_API_KEY`, online consume only |

## Prepare the image and private directories

From the repository root, run `bash analysis/pipeline/phases/build_image.sh
--list-context` to inspect the source files that will be sent to Docker. Then
run `bash analysis/pipeline/phases/build_image.sh crux-scanner:local`. This
uses the existing [pipeline Dockerfile](../Dockerfile) with a temporary build
directory containing only the listed files. Keep input artifacts, journals, exports, and credentials
outside the repository and build context. You can also set `SCANNER_IMAGE` to a
trusted prebuilt image; use a digest on a shared machine.

Set the four `SCANNER_*_DIR` variables below to **absolute** paths in a private
operator directory. The commands assume the directories are writable by your
account and Docker can bind-mount them. Do not broaden permissions to fix a
mount failure. Place the approved `analysis.duckdb` and `paper.toml` in `input`.
Keep the source and its canonical container path unchanged through processing.
Use a separate state directory for each run/snapshot.

```bash
umask 077
export SCANNER_STATE=/absolute/path/to/private-scanner-workspace
export SCANNER_INPUT_DIR="$SCANNER_STATE/input"
export SCANNER_JOURNAL_DIR="$SCANNER_STATE/journal"
export SCANNER_EVENTS_DIR="$SCANNER_STATE/events-store"
export SCANNER_EXPORT_DIR="$SCANNER_STATE/export"
export SCANNER_UID="$(id -u)" SCANNER_GID="$(id -g)"
mkdir -p "$SCANNER_INPUT_DIR" "$SCANNER_JOURNAL_DIR" "$SCANNER_EVENTS_DIR" "$SCANNER_EXPORT_DIR"
scanner_compose() {
  docker compose --env-file /dev/null -f analysis/pipeline/phases/compose.yaml "$@"
}
scanner_compose --profile '*' config -q
```

Use `config -q`, not plain `config`, when credentials are present; plain config
can print interpolated credentials. An environment variable in a container is
still readable by a host operator with Docker access. Do not paste credentials
into command arguments, commit them, or run on a host you do not trust.

## Plan and prepare the callback

Planning is local, with no provider calls. This example uses catalog run `tabpfn`
with its approved paper. Change both the example catalog and snapshot to your
approved inputs. Run only one journal writer at a time. Keep the DuckDB file and
its associated state together; copy it only when the writer has stopped and the
database is closed or checkpointed.

```bash
scanner_compose run --rm --no-deps phase1_submit plan \
  --database /scanner/journal/scanner.duckdb --silver /scanner/input/analysis.duckdb \
  --snapshot pilot --catalog-run tabpfn --paper /scanner/input/paper.toml
```

Load `OPENROUTER_WEBHOOK_SECRET` from your approved credential source. Start
only the listener with `scanner_compose up -d --no-deps phase2_webhook`. It
publishes inbound traffic on host loopback only (`127.0.0.1:8080`); the container
binds to all its interfaces so Docker can forward that port. There is no
published port for phases 1 or 3.

If a callback must reach this workstation, use an operator-approved HTTPS
endpoint. An optional host-side ngrok tunnel is **not** started by Compose:

```bash
ngrok config check
ngrok http --inspect=false http://127.0.0.1:8080
```

Choose the tunnel's HTTPS URL and add `/webhooks/openrouter-batch`. Ensure
request inspection, capture, and replay tooling are disabled. The endpoint is
public during the tunnel lifetime even though the host port is loopback-only.
The listener accepts signed POSTs at the callback path; do not expose other
services, ports, or local files via the tunnel. Stop the tunnel and listener when
callbacks are no longer needed. `ngrok config check` verifies configuration
syntax, not connectivity or a working public callback.

## Submit only after paid work is approved

By default, provide a fresh dedicated key with a non-resetting provider-side limit
of **$1,000 or less** that includes BYOK charges. If the operator explicitly approves
a larger key limit, `--use-verified-run-budget` keeps the sealed pilot within the
separate $1,000 budget: it checks public native batch tariffs, the full context
capacity (no cache discount), cache-write and output/reasoning charges, all
120 possible requests, and a 20% fee margin. It fails closed on missing rates or
insufficient key balance. This alternative bounds planned charges at current prices;
it does not change the provider's key limit. Neither mode authorizes additional
requests. Confirm that sending these source logs and prompts is approved.

After those checks, load the dedicated key from your approved credential source.
If the source supplies it as `OPENROUTER_API_KEY`, map it into Phase 1 only for
the submit invocation. Set `SCANNER_CALLBACK_URL` to the HTTPS callback above.

```bash
OPENROUTER_PHASE1_API_KEY="${OPENROUTER_API_KEY:?load the approved dedicated key}" \
  scanner_compose run --rm --no-deps phase1_submit submit \
  --database /scanner/journal/scanner.duckdb --snapshot pilot \
  --callback-url "${SCANNER_CALLBACK_URL:?set the HTTPS callback URL}" \
  --allow-log-egress --confirm-dedicated-key
```

Do not blindly resubmit a job whose acknowledgement was lost. Check the journal
and reconcile against the provider before deciding whether any new POST is safe.

## Consume and export

Start consumption after the submit writer exits. Phase 3 uses its authorized
`OPENROUTER_API_KEY` to retrieve receipts for existing jobs; it does not submit
inference. `--recover-missed` explicitly checks known receipts when callbacks
are unavailable. Use `--offline` when all required receipts are already in the
private storage directory and no provider connection is desired.

Webhook processing, polling, and offline replay use the same receipt checks. For
an undated model slug, OpenRouter may report the exact slug or that slug with a
`-YYYYMMDD` or `-YYYY-MM-DD` release date. A version-pinned request requires an
exact match. The archived receipt retains the provider's original model ID;
batch identity, counts, and result IDs are checked before it is saved.

```bash
scanner_compose run --rm --no-deps phase3_process consume \
  --database /scanner/journal/scanner.duckdb --snapshot pilot --storage /scanner/events

scanner_compose run --rm --no-deps phase3_process export \
  --database /scanner/journal/scanner.duckdb --snapshot pilot --output /scanner/export/pilot-v1
```

Choose a new export directory; do not treat it as published until `summary.json`
exists. The export includes a private journal and Parquet tables. Keep them
private even if they do not contain the entire source log.

## Move event storage or computing off the workstation

The filesystem event root contains `events/<event_id>.json` and
`receipts/<batch_id>.json`. For S3, run the webhook without `SCANNER_EVENT_DIR`
and set `SCANNER_EVENT_BUCKET` and optional `SCANNER_EVENT_PREFIX` instead. Point
processing at the same `s3://bucket/prefix` with `--storage`; its `--output` also
accepts a new S3 prefix. The shown Compose file is the filesystem configuration,
not an S3 deployment. Use individually scoped workload roles, not baked keys.
Only ingress writes events; processing can read those events and write receipts
and exports. The webhook does not fetch provider receipts or open DuckDB.

For a managed deployment, use the same image with entrypoint overrides for ECS
one-off submit/processing tasks and a dedicated HTTPS webhook service. For Lambda
ingress, use `analysis.pipeline.phases.phase2_webhook.lambda_handler.handler` with
API Gateway HTTP API v2. Preserve the original signed body bytes and signature
header, and use the S3 spool rather than Lambda's temporary storage. A container's
ephemeral filesystem does not provide a shared journal across tasks: use an exclusive writer and a
durable checkpoint/restore workflow, and preserve the Silver source's canonical
path and digest. These are migration requirements, not automatic deployments.