"""Run one sealed scanner stage in a dedicated AWS Fargate task."""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import stat
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

import boto3  # type: ignore[import-untyped]
import duckdb

from .s3_store import S3Store
from .scan_catalog_config import RUBRICS, RUNS
from .scanner import Scanner, encode, export_scanner, identity
from .scanner_checkpoint import CheckpointError, ScannerCheckpoint
from .scanner_checks import check_scanner
from .scanner_results import EVENT_FORMAT, RESULT_SCHEMAS
from .scanner_router import ROUTES, OpenRouter, RouterError, request_body
from .scanner_source import file_digest
from .silver_dataset import SCHEMA_VERSION as SILVER_VERSION

WORKSPACE = Path("/tmp/crux-scanner")
PAPER_KEY = "scanner/input/paper.toml"
SCANNER_ROOT = "scanner/v1"
METADATA_MAX_BYTES = 1024 * 1024
MAX_PUT_BYTES = 5 * 1024**3
TERMINAL_REQUEST_STATES = {"complete", "failed", "partial"}


class WorkerError(RuntimeError):
    """Report a scanner worker precondition without printing private inputs."""


def identifier(value: str) -> str:
    """Validate a run or snapshot identifier before constructing file or object paths.

    :param value: Caller-supplied identifier.
    :returns: Validated identifier.
    :raises argparse.ArgumentTypeError: The name cannot be used as one path component.
    """
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", value):
        raise argparse.ArgumentTypeError("Use 1–80 letters, digits, underscores, dots, or hyphens")
    return value


def _positive(value: str) -> int:
    """Parse a positive invocation-wide item limit.

    :param value: CLI limit as text.
    :returns: Positive item limit.
    :raises argparse.ArgumentTypeError: The item limit is not positive.
    """
    if (limit := int(value)) < 1:
        raise argparse.ArgumentTypeError("Require a positive request limit")
    return limit


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse one scanner stage and enforce stage-specific options.

    :param argv: Explicit CLI arguments or None to read the process arguments.
    :returns: Namespaced options for the selected stage.
    """
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    stages = parser.add_subparsers(dest="stage", required=True)
    for stage in ("plan", "submit", "poll", "export"):
        action = stages.add_parser(stage, allow_abbrev=False)
        action.add_argument("--run-slug", type=identifier, required=True)
        action.add_argument("--snapshot", type=identifier, required=True)
        if stage == "plan":
            action.add_argument("--catalog-run", choices=RUNS, required=True)
        if stage == "submit":
            action.add_argument("--allow-log-egress", action="store_true", required=True)
            action.add_argument("--max-items", type=_positive)
    return parser.parse_args(argv)


@contextmanager
def _workspace(root: Path, run_slug: str, snapshot: str) -> Iterator[Path]:
    """Create a fresh private stage directory at a reproducible absolute path.

    :param root: Absolute task-local root.
    :param run_slug: Validated run slug.
    :param snapshot: Validated snapshot identifier.
    :yields: A stage workspace removed on exit.
    :raises WorkerError: The root is unsafe or the workspace already exists.
    """
    if not root.is_absolute():
        raise WorkerError("Scanner scratch root must be absolute")
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise WorkerError("Scanner scratch root is not a private directory")
    path = root.resolve(strict=True) / identity(run_slug, snapshot)
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        raise WorkerError("Scanner work directory is not fresh") from None
    try:
        yield path
    finally:
        shutil.rmtree(path)


def _read_metadata(store: S3Store, suffix: str) -> bytes:
    """Read one bounded manifest or paper input from the exact scoped key.

    :param store: Scoped S3 store.
    :param suffix: Fixed snapshot-relative control or paper key.
    :returns: The exact metadata bytes.
    :raises WorkerError: The object is empty or too large.
    """
    response = store.client.get_object(Bucket=store.bucket, Key=f"{store.prefix}/{suffix}")
    with closing(response["Body"]) as stream:
        data = stream.read(METADATA_MAX_BYTES + 1)
    if not isinstance(data, bytes) or not data or len(data) > METADATA_MAX_BYTES:
        raise WorkerError("Invalid scanner input metadata size")
    return data


def _download_silver(store: S3Store, run_slug: str, silver: Path) -> dict:
    """Stage the exact completed Silver artifact and verify its bytes against the manifest.

    :param store: Scoped S3 store.
    :param run_slug: Expected run in the Silver manifest.
    :param silver: Stable local destination in the private workspace.
    :returns: Exact key, byte count and digest.
    :raises WorkerError: The manifest or downloaded file does not describe the expected Silver.
    """
    manifest = json.loads(_read_metadata(store, "silver/manifest.json"))
    if (
        not isinstance(manifest, dict)
        or manifest.get("status") != "complete"
        or manifest.get("run_slug") != run_slug
        or manifest.get("schema_version") != SILVER_VERSION
    ):
        raise WorkerError("Scanner requires the matching completed Silver manifest")
    database = manifest.get("database")
    key = f"{store.prefix}/silver/v{SILVER_VERSION}/analysis.duckdb"
    if not isinstance(database, dict) or database.get("key") != key:
        raise WorkerError("Silver database key is outside the expected snapshot path")
    size, digest = database.get("bytes"), database.get("sha256")
    if type(size) is not int or size <= 0 or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise WorkerError("Invalid Silver database checksum or size")
    store.client.download_file(store.bucket, key, str(silver))
    if silver.stat().st_size != size or file_digest(silver) != digest:
        raise WorkerError("Silver database does not match its completed manifest")
    return {"key": key, "bytes": size, "sha256": digest}


def _prompts(db: duckdb.DuckDBPyConnection) -> list[list[str]]:
    """Return ordered prompt identities from the journal and verify their stored contents.

    :param db: Initialized scanner journal.
    :returns: One name and hash per pinned prompt, ordered by name and hash.
    :raises WorkerError: A prompt's contents do not match its identity.
    """
    rows = db.execute("""
        select distinct r.prompt_name, r.prompt_hash, p.base, p.question, f.result_format
        from int_scan_runs r left join scan_prompts p using (prompt_hash)
        left join scan_prompt_formats f using (prompt_hash) order by 1, 2
    """).fetchall()
    for _, digest, base, question, format_name in rows:
        if (
            format_name != EVENT_FORMAT
            or not isinstance(base, str)
            or not isinstance(question, str)
            or digest != identity(format_name, RESULT_SCHEMAS[format_name], base, question)
        ):
            raise WorkerError("Scanner prompt contents do not match the sealed catalog")
    return [[name, digest] for name, digest, *_ in rows]


def _verify_routes(db: duckdb.DuckDBPyConnection, snapshot: str) -> None:
    """Fail closed before submitting if this image renders a different pinned route.

    :param db: Restored scanner journal.
    :param snapshot: Pinned snapshot identifier.
    :raises WorkerError: The current routes cannot submit the pinned model configuration.
    """
    for run_id, model, name, prompt_hash, transport in db.execute(
        "select run_id,model,prompt_name,prompt_hash,transport from int_scan_runs"
    ).fetchall():
        if model not in ROUTES or transport != "batch":
            raise WorkerError("Scanner model or transport differs from the sealed plan")
        config = request_body(model, "prefix", "question", batch=True, result_format=EVENT_FORMAT)
        if run_id != identity(snapshot, name, prompt_hash, model, transport, config):
            raise WorkerError("Scanner model configuration differs from the sealed plan")


def _verify_plan(db: duckdb.DuckDBPyConnection, args: argparse.Namespace, store: S3Store) -> dict:
    """Verify the restored checkpoint belongs to this sealed run, snapshot and prompt set.

    :param db: Restored scanner journal opened read-only.
    :param args: Requested scanner stage and scope.
    :param store: Expected S3 bucket and prefix of the restored journal.
    :returns: Validated plan metadata.
    :raises WorkerError: The restored journal conflicts with the requested stage or plan.
    """
    rows = db.execute("select seal from scan_worker_plan").fetchall()
    if len(rows) != 1:
        raise WorkerError("Scanner checkpoint is missing a sealed plan")
    seal = json.loads(rows[0][0])
    catalog = seal.get("catalog_run") if isinstance(seal, dict) else None
    if (
        catalog not in RUNS
        or seal.get("schema_version") != 1
        or seal.get("bucket") != store.bucket
        or seal.get("scope") != store.prefix
        or seal.get("snapshot") != args.snapshot
        or seal.get("run_slug") != args.run_slug
        or (args.stage == "plan" and catalog != args.catalog_run)
    ):
        raise WorkerError("Scanner checkpoint does not match the selected sealed plan")
    prompts = _prompts(db)
    if prompts != seal.get("prompts") or [row[0] for row in prompts] != sorted(
        f"{catalog}/{rubric}" for rubric in RUBRICS
    ):
        raise WorkerError("Scanner prompt set differs from the sealed plan")
    sources = db.execute("select snapshot_id,source_hash from scan_snapshot").fetchall()
    if sources != [(args.snapshot, seal["silver"]["sha256"])]:
        raise WorkerError("Scanner journal is pinned to a different Silver snapshot")
    if db.execute("select distinct snapshot_id from int_scan_runs").fetchall() != [(args.snapshot,)]:
        raise WorkerError("Scanner journal contains runs from a different snapshot")
    count = db.execute("select count(*) from int_scan_requests").fetchall()[0][0]
    if count < 1 or count != seal.get("work_items"):
        raise WorkerError("Scanner request count differs from the sealed plan")
    return seal


def _verify_silver_pin(db: duckdb.DuckDBPyConnection, seal: dict, silver: Path, artifact: dict) -> None:
    """Ensure source path, digest and key match the original plan before any transport.

    :param db: Scanner journal with a verified sealed plan.
    :param seal: Plan metadata from the journal.
    :param silver: Staged Silver database file.
    :param artifact: Verified key, byte count and digest of the staged file.
    :raises WorkerError: The artifact or local path differs from planning.
    """
    if seal.get("silver") != artifact or seal.get("silver_path") != str(silver):
        raise WorkerError("Silver artifact changed after scanner planning")
    paths = db.execute("select snapshot_id,source_path from scan_silver_paths").fetchall()
    if paths != [(seal["snapshot"], str(silver))]:
        raise WorkerError("Scanner journal Silver source path does not match its plan")


def _save(db: duckdb.DuckDBPyConnection, checkpoint: ScannerCheckpoint, database: Path) -> None:
    """Checkpoint committed DuckDB bytes and make the result durable through the writer fence.

    :param db: Open writable journal connection without an active transaction.
    :param checkpoint: Store writer for the current stage.
    :param database: Path to the journal bound to db.
    """
    db.execute("checkpoint")
    checkpoint.save(database)


def _plan(args: argparse.Namespace, store: S3Store, checkpoint: ScannerCheckpoint, database: Path) -> dict:
    """Create and durably save the only plan allowed for this run snapshot.

    :param args: Scoped plan stage options.
    :param store: Scoped S3 store.
    :param checkpoint: Exclusive checkpoint writer with no previous plan.
    :param database: Fresh journal destination.
    :returns: Number of planned requests and whether the plan was reused.
    :raises WorkerError: The snapshot has no requests to seal.
    """
    silver = database.with_name("analysis.duckdb")
    artifact = _download_silver(store, args.run_slug, silver)
    paper = database.with_name("paper.toml")
    paper.write_bytes(_read_metadata(store, PAPER_KEY))
    with duckdb.connect(str(database)) as db:
        count = Scanner(db).plan_catalog(silver, args.snapshot, args.catalog_run, paper=paper)
        if not count:
            raise WorkerError("Scanner plan produced no requests")
        seal = {
            "schema_version": 1,
            "bucket": store.bucket,
            "scope": store.prefix,
            "snapshot": args.snapshot,
            "run_slug": args.run_slug,
            "silver": artifact,
            "silver_path": str(silver),
            "catalog_run": args.catalog_run,
            "work_items": count,
            "paper_sha256": file_digest(paper),
            "prompts": _prompts(db),
        }
        db.execute("create table scan_worker_plan (seal json not null)")
        db.execute("insert into scan_worker_plan values (?)", [encode(seal)])
        _verify_silver_pin(db, seal, silver, artifact)
        _save(db, checkpoint, database)
    return {"work_items": count, "reused_plan": False}


def _publish_parquet(store: S3Store, suffix: str, local: Path) -> dict:
    """Upload a new encrypted Parquet object without overwriting an existing key.

    :param store: Scoped S3 store.
    :param suffix: Unique snapshot-relative artifact key.
    :param local: Closed Parquet file.
    :returns: Verified object key, byte count and checksum.
    :raises WorkerError: The file is outside the S3 single-object PUT range.
    """
    key = f"{store.prefix}/{suffix}"
    size, digest = local.stat().st_size, file_digest(local)
    if not 0 < size <= MAX_PUT_BYTES:
        raise WorkerError("Scanner export file is outside the S3 single-PUT range")
    with local.open("rb") as stream:
        store.client.put_object(
            Bucket=store.bucket,
            Key=key,
            Body=stream,
            ContentLength=size,
            IfNoneMatch="*",
            ServerSideEncryption="AES256",
            ContentType="application/vnd.apache.parquet",
            ChecksumSHA256=base64.b64encode(bytes.fromhex(digest)).decode(),
        )
    return {"key": key, "bytes": size, "sha256": digest}


def _export(store: S3Store, reference: dict | None, database: Path, seal: dict) -> dict:
    """Validate, export and publish an immutable manifest for exactly this checkpoint.

    :param store: Scoped S3 store.
    :param reference: Immutable checkpoint object that was restored.
    :param database: Closed restored scanner journal.
    :param seal: Verified sealed plan metadata.
    :returns: Export manifest key and request coverage.
    :raises WorkerError: No valid checkpoint is available to export.
    """
    if reference is None:
        raise WorkerError("Scanner export has no restored checkpoint reference")
    check_scanner(database)
    directory = database.with_name("parquet")
    with duckdb.connect(str(database), read_only=True) as db:
        states = dict(
            db.execute("select state,count(*) from int_scan_requests group by state order by state").fetchall()
        )
        export_scanner(db, directory)
    prefix = f"{SCANNER_ROOT}/exports/{uuid4().hex}"
    files = {
        path.stem: _publish_parquet(store, f"{prefix}/{path.name}", path)
        for path in sorted(directory.glob("*.parquet"))
    }
    suffix = f"{prefix}/manifest.json"
    status = "complete" if set(states) <= TERMINAL_REQUEST_STATES else "partial"
    manifest = {
        "status": status,
        "publication_status": "complete",
        "run_slug": seal["run_slug"],
        "snapshot": seal["snapshot"],
        "catalog_run": seal["catalog_run"],
        "silver": seal["silver"],
        "checkpoint": reference,
        "tables": files,
        "coverage": {
            "status": "terminal" if status == "complete" else "partial",
            "requests": sum(states.values()),
            "request_states": states,
        },
    }
    payload = encode(manifest).encode()
    store.client.put_object(
        Bucket=store.bucket,
        Key=f"{store.prefix}/{suffix}",
        Body=payload,
        IfNoneMatch="*",
        ServerSideEncryption="AES256",
        ContentType="application/json",
        ChecksumSHA256=base64.b64encode(hashlib.sha256(payload).digest()).decode(),
    )
    return {"status": status, "manifest_key": f"{store.prefix}/{suffix}", "coverage": manifest["coverage"]}


def _router() -> OpenRouter:
    """Read one raw SecureString only in provider stages; never surface credential errors.

    :returns: OpenRouter transport with the configured credential.
    :raises WorkerError: The exact parameter could not be read as a valid SecureString.
    """
    _require_fargate()
    try:
        parameter = boto3.client("ssm").get_parameter(Name="/crux/analysis/openrouter", WithDecryption=True)[
            "Parameter"
        ]
        if parameter.get("Type") == "SecureString" and isinstance(parameter.get("Value"), str):
            return OpenRouter(parameter["Value"])
    except Exception:
        raise WorkerError("Could not read the scanner OpenRouter credential") from None
    raise WorkerError("Scanner OpenRouter parameter is not a valid SecureString")


def run_stage(
    args: argparse.Namespace,
    store: S3Store,
    *,
    checkpoint: ScannerCheckpoint | None = None,
    router_factory: Callable[[], OpenRouter] | None = None,
    workspace_root: Path = WORKSPACE,
) -> dict:
    """Run one stage with a scoped store and injectable checkpoint and router dependencies.

    :param args: Validated options from parse_args.
    :param store: Run/snapshot-scoped artifact store.
    :param checkpoint: Optional injected checkpoint implementation.
    :param router_factory: Optional transport constructor for provider stages.
    :param workspace_root: Absolute private staging root, stable across task invocations.
    :returns: Public counts or immutable export manifest key, without payload contents.
    :raises WorkerError: The stage, scope, egress approval, or restored plan is invalid.
    """
    scope = f"runs/{identifier(args.run_slug)}/{identifier(args.snapshot)}"
    if store.prefix != scope or args.stage not in {"plan", "submit", "poll", "export"}:
        raise WorkerError("Scanner stage or artifact namespace is invalid")
    if args.stage == "submit" and not getattr(args, "allow_log_egress", False):
        raise WorkerError("Scanner submit requires explicit log egress approval")
    if checkpoint is None:
        checkpoint = ScannerCheckpoint(store)
    with _workspace(workspace_root, args.run_slug, args.snapshot) as scratch, checkpoint.writer():
        database = scratch / "scanner.duckdb"
        if not checkpoint.restore(database):
            if args.stage != "plan":
                raise WorkerError("Plan the scanner snapshot before running this stage")
            return _plan(args, store, checkpoint, database)
        with duckdb.connect(str(database), read_only=True) as db:
            seal = _verify_plan(db, args, store)
            if args.stage == "plan":
                return {"work_items": seal["work_items"], "reused_plan": True}
            if args.stage == "submit":
                _verify_routes(db, args.snapshot)
            if args.stage in {"submit", "poll"}:
                silver = scratch / "analysis.duckdb"
                artifact = _download_silver(store, args.run_slug, silver)
                _verify_silver_pin(db, seal, silver, artifact)
        if args.stage == "export":
            return _export(store, checkpoint.reference, database, seal)
        router = (router_factory or _router)()
        with duckdb.connect(str(database)) as db:
            scanner = Scanner(db, checkpoint=lambda: _save(db, checkpoint, database))
            if args.stage == "submit":
                return {"dispatched": scanner.dispatch(router, args.snapshot, args.max_items)}
            return {"reconciled": scanner.reconcile(router, args.snapshot)}


def _require_fargate() -> None:
    """Reject accidental local runs without accessing a metadata endpoint or AWS.

    :raises WorkerError: The expected Fargate runtime markers are not present.
    """
    metadata = os.environ.get("ECS_CONTAINER_METADATA_URI_V4", "")
    if os.environ.get("AWS_EXECUTION_ENV") != "AWS_ECS_FARGATE" or not re.fullmatch(
        r"http://169\.254\.170\.2/v4/[A-Za-z0-9_-]+", metadata
    ):
        raise WorkerError("Scanner worker must run in the dedicated AWS Fargate task")


def main(argv: Sequence[str] | None = None) -> None:
    """Run the dedicated worker and print only a sanitized outcome.

    :param argv: Explicit CLI arguments or None to read the process arguments.
    """
    args = parse_args(argv)
    try:
        _require_fargate()
        store = S3Store(boto3.client("s3"), os.environ["ARTIFACT_BUCKET"], f"runs/{args.run_slug}/{args.snapshot}")
        result = run_stage(args, store)
    except (WorkerError, CheckpointError, RouterError) as error:
        sys.exit(str(error))
    except Exception:
        sys.exit("Scanner stage failed; check the scoped checkpoint and stage inputs before retrying")
    print(encode({"stage": args.stage, **result}))
