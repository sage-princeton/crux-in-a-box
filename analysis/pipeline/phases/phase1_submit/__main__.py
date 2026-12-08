"""Seal an exactly-50-observation scanner pilot, then submit it with a capped dedicated key."""

import argparse
import hashlib
import json
import os
import re
import socket
import sys
from collections.abc import Sequence
from decimal import Decimal
from ipaddress import ip_address
from pathlib import Path

import duckdb

from ...scan_catalog_config import RUBRICS, RUNS
from ...scanner import Scanner, encode, identity
from ...scanner_results import LEGACY_FORMAT, RESULT_SCHEMAS
from ...scanner_router import MAX_OUTPUT_TOKENS, PILOT_ROUTES, OpenRouter, callback_host, request_body
from ...scanner_source import silver_stamp, verified_silver_digest
from .prices import bound_pilot

EXPECTED_ROWS = 50
MAX_WINDOWS = 8
MAX_ITEMS = 120
MAX_USD = Decimal(1000)
KEY_ENV = "OPENROUTER_PHASE1_API_KEY"


class PilotError(RuntimeError):
    """A Phase 1 safety gate rejected the requested operation."""


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse stage-specific options without reading credentials or contacting any service.

    :param argv: Arguments, or None for process arguments.
    :returns: Options for one Phase 1 stage.
    """
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    stages = parser.add_subparsers(dest="stage", required=True)
    plan = stages.add_parser("plan", allow_abbrev=False)
    submit = stages.add_parser("submit", allow_abbrev=False)
    for stage in (plan, submit):
        stage.add_argument("--database", required=True, type=Path)
        stage.add_argument("--snapshot", required=True)
    plan.add_argument("--silver", required=True, type=Path)
    mode = plan.add_mutually_exclusive_group(required=True)
    mode.add_argument("--catalog-run", choices=RUNS)
    mode.add_argument("--prompts", type=Path)
    plan.add_argument("--paper", type=Path)
    submit.add_argument("--callback-url", required=True)
    submit.add_argument("--allow-log-egress", action="store_true", required=True)
    submit.add_argument("--confirm-dedicated-key", action="store_true", required=True)
    submit.add_argument("--use-verified-run-budget", action="store_true", help="Allow a larger key cap only when the entire sealed run fits $1,000 at current worst-case native batch tariffs")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", args.snapshot):
        parser.error("Supply a path-safe snapshot identifier")
    if args.stage == "plan" and (args.catalog_run is None) != (args.paper is None):
        parser.error("Use --catalog-run with --paper, or use --prompts by itself")
    return args


def _silver_pin(path: Path) -> str:
    """Check the actual observation count of a closed Silver file and pin its bytes.

    :param path: Canonical absolute Silver path.
    :returns: SHA-256 of the verified file.
    :raises PilotError: Silver is not an exactly-50-observation snapshot.
    """
    stamp = silver_stamp(path)
    digest = verified_silver_digest(path, stamp)
    with duckdb.connect(str(path), read_only=True, config={"enable_external_access": "false"}) as db:
        count = db.execute("select count(*) from int_observations").fetchall()[0][0]
    if count != EXPECTED_ROWS or silver_stamp(path) != stamp:
        raise PilotError("Phase 1 requires an unchanged Silver file with exactly 50 observations")
    return digest


def _plan_shape(db: duckdb.DuckDBPyConnection, snapshot: str) -> dict:
    """Verify the complete 3-model by 5-prompt by at-most-8-window request grid.

    :param db: Pilot journal.
    :param snapshot: Pinned snapshot identifier.
    :returns: Counts and a hash of the logical plan.
    :raises PilotError: The model, prompt, window, or request set is not the bounded pilot.
    """
    windows = db.execute("select window_id,snapshot_id from int_windows order by ordinal").fetchall()
    if not 1 <= len(windows) <= MAX_WINDOWS or any(snap != snapshot for _, snap in windows):
        raise PilotError("Phase 1 requires one to eight windows in the sealed snapshot")
    runs = db.execute("""
        select run_id,snapshot_id,model,prompt_name,prompt_hash,transport,base,question,result_format
        from int_scan_runs left join scan_prompts using(prompt_hash)
        left join scan_prompt_formats using(prompt_hash) order by run_id
    """).fetchall()
    prompts: dict[str, str] = {}
    routes = set()
    for run_id, snap, model, name, digest, transport, base, question, fmt in runs:
        if not all(isinstance(value, str) and value for value in (name, base, question)) or fmt not in {
            None,
            *RESULT_SCHEMAS,
        }:
            raise PilotError("Invalid pinned Phase 1 prompt")
        expected = identity(base, question) if fmt is None else identity(fmt, RESULT_SCHEMAS[fmt], base, question)
        if snap != snapshot or transport != "batch" or model not in PILOT_ROUTES or digest != expected:
            raise PilotError("Invalid pinned Phase 1 run")
        config = request_body(
            model, "prefix", "question", batch=True, result_format=fmt or LEGACY_FORMAT, models=PILOT_ROUTES
        )
        if config["max_tokens"] != MAX_OUTPUT_TOKENS or MAX_OUTPUT_TOKENS != 12_000:
            raise PilotError("Phase 1 requires the pinned 12,000 output-token limit")
        if (
            run_id != identity(snapshot, name, digest, model, transport, config)
            or prompts.setdefault(name, digest) != digest
        ):
            raise PilotError("Phase 1 run configuration changed")
        routes.add((model, name))
    if (
        len(prompts) != len(RUBRICS)
        or len(runs) != 15
        or routes != {(model, name) for model in PILOT_ROUTES for name in prompts}
    ):
        raise PilotError("Phase 1 requires five prompts for each of the three pinned models")
    works = db.execute("select work_id,run_id,chunk_key from int_scan_requests order by work_id").fetchall()
    expected_works = {
        (hashlib.sha256((run[0] + window[0]).encode()).hexdigest(), run[0], window[0])
        for run in runs
        for window in windows
    }
    if len(works) > MAX_ITEMS or set(works) != expected_works:
        raise PilotError("Phase 1 request IDs do not match the sealed, at-most-120-item pilot")
    return {"windows": len(windows), "work_items": len(works), "plan_hash": identity(works)}


def _plan(args: argparse.Namespace) -> dict:
    """Build and seal a paid-eligible pilot without making network requests.

    :param args: Validated Phase 1 plan options.
    :returns: Safe counts for the sealed plan.
    :raises PilotError: Inputs or the proposed pilot are not eligible.
    """
    silver = args.silver.resolve(strict=True)
    database = args.database.resolve()
    if database == silver or database.exists() or database.with_name(database.name + ".wal").exists():
        raise PilotError("Plan requires a new persistent journal path separate from Silver")
    digest = _silver_pin(silver)
    if args.prompts is not None and len([path for path in args.prompts.glob("*.md") if path.name != "base.md"]) != len(
        RUBRICS
    ):
        raise PilotError("Use an approved prompt directory with base.md and exactly five rubric Markdown files")
    with duckdb.connect(str(database)) as db:
        if db.execute("show tables").fetchall():
            raise PilotError("Plan requires a fresh, empty journal")
        scanner = Scanner(db, models=PILOT_ROUTES)
        if args.prompts is not None:
            scanner.plan(silver, args.snapshot, args.prompts)
        else:
            scanner.plan_catalog(silver, args.snapshot, args.catalog_run, paper=args.paper)
        shape = _plan_shape(db, args.snapshot)
        _assert_pin(db, args.snapshot, silver, digest)
        db.execute(
            "create table phase1_plan (seal json not null, key_hash varchar, callback_hash varchar, key_limit decimal(38,18))"
        )
        db.execute(
            "insert into phase1_plan (seal) values (?)",
            [
                encode(
                    {
                        "version": 1,
                        "snapshot": args.snapshot,
                        "silver_path": str(silver),
                        "silver_sha256": digest,
                        **shape,
                    }
                )
            ],
        )
        db.execute("checkpoint")
    return {"observations": EXPECTED_ROWS, "windows": shape["windows"], "work_items": shape["work_items"]}


def _assert_pin(db: duckdb.DuckDBPyConnection, snapshot: str, silver: Path, digest: str) -> None:
    """Require journal source identity and canonical reader path to agree with the seal.

    :param db: Persistent pilot journal.
    :param snapshot: Phase 1 snapshot identifier.
    :param silver: Original canonical Silver path.
    :param digest: Verified Silver SHA-256.
    :raises PilotError: The journal source pin does not match.
    """
    rows = db.execute("""
        select snapshot_id,source_hash,source_path
        from scan_snapshot full outer join scan_silver_paths using(snapshot_id)
    """).fetchall()
    if rows != [(snapshot, digest, str(silver))]:
        raise PilotError("The Phase 1 journal points to a different Silver snapshot")


def _verify_callback(url: str) -> None:
    """Permit only the fixed HTTPS webhook on a currently public routable host.

    :param url: Operator-supplied webhook URL; never echoed.
    :raises PilotError: The destination is malformed, unresolved, or non-public.
    """
    try:
        host = callback_host(url)
        addresses = [ip_address(entry[4][0]) for entry in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    except (OSError, ValueError):
        raise PilotError("Supply a public HTTPS callback with the fixed OpenRouter webhook path") from None
    if not addresses or any(not address.is_global or address.is_multicast for address in addresses):
        raise PilotError("The OpenRouter callback must resolve only to public addresses")


def _amount(data: dict, field: str) -> Decimal:
    """Parse a known numeric budget field, rejecting nulls and nonfinite values.

    :param data: Provider-verified key metadata.
    :param field: Recognized key metadata field name.
    :returns: Finite nonnegative monetary amount.
    :raises PilotError: The provider omitted a value or did not return a known numeric amount.
    """
    raw = data.get(field)
    if type(raw) not in {int, float}:
        raise PilotError("OpenRouter did not verify all required key budget fields")
    value = Decimal(str(raw))
    if not value.is_finite() or value < 0:
        raise PilotError("OpenRouter returned invalid key budget metadata")
    return value


def _verify_key(payload: dict, pinned_limit: Decimal | None, run_bound: Decimal | None = None) -> Decimal:
    """Require a non-resetting, BYOK-inclusive, paid cap and initially unused key.

    :param payload: Response from authenticated GET /api/v1/key.
    :param pinned_limit: First approved provider key limit, if this pilot already started.
    :param run_bound: Optional conservative quote for every logical request in the sealed run.
    :returns: Verified cap in USD.
    :raises PilotError: The provider did not confirm an eligible key.
    """
    data = payload.get("data")
    if (
        not isinstance(data, dict)
        or "limit_reset" not in data
        or data["limit_reset"] is not None
        or data.get("include_byok_in_limit") is not True
        or data.get("is_free_tier") is not False
        or data.get("is_management_key", False) is not False
    ):
        raise PilotError("Require a dedicated paid OpenRouter key with a non-resetting BYOK-inclusive cap")
    limit, remaining = _amount(data, "limit"), _amount(data, "limit_remaining")
    usage, byok_usage = _amount(data, "usage"), _amount(data, "byok_usage")
    eligible = limit <= MAX_USD if run_bound is None else Decimal(0) < run_bound <= min(MAX_USD, remaining)
    if not eligible or not 0 < remaining <= limit or (pinned_limit is not None and limit > pinned_limit):
        raise PilotError("The OpenRouter key must have a positive balance within its pinned limit of at most $1000")
    if pinned_limit is None and (usage or byok_usage or remaining != limit):
        raise PilotError("Start Phase 1 with a fresh dedicated OpenRouter key and its full balance")
    return limit


def _submit(args: argparse.Namespace) -> dict:
    """Recheck the seal, callback and provider key before sending any log data.

    :param args: Validated Phase 1 submission options.
    :returns: Number of newly dispatched requests.
    :raises PilotError: The plan, route, callback, or credentials are not approved.
    """
    if not (args.allow_log_egress and args.confirm_dedicated_key):
        raise PilotError("Phase 1 submit requires explicit egress and dedicated-key confirmation")
    database = args.database.resolve(strict=True)
    if not database.is_file():
        raise PilotError("Use the persistent sealed Phase 1 journal")
    with duckdb.connect(str(database)) as db:
        records = db.execute("select seal,key_hash,callback_hash,key_limit from phase1_plan").fetchall()
        if len(records) != 1:
            raise PilotError("Phase 1 journal has no unique sealed plan")
        raw, key_hash, callback_hash, old_limit = records[0]
        seal = json.loads(raw)
        if seal.get("version") != 1 or seal.get("snapshot") != args.snapshot:
            raise PilotError("The requested snapshot does not match the Phase 1 seal")
        if any(seal.get(name) != value for name, value in _plan_shape(db, args.snapshot).items()):
            raise PilotError("The Phase 1 plan changed after sealing")
        silver = Path(seal["silver_path"])
        digest = _silver_pin(silver)
        if digest != seal.get("silver_sha256"):
            raise PilotError("The Phase 1 Silver file changed after sealing")
        _assert_pin(db, args.snapshot, silver, digest)
        if not db.execute("select 1 from int_scan_requests where state='queued' limit 1").fetchall():
            return {"dispatched": 0}
        api_key = os.environ.get(KEY_ENV)
        if not api_key:
            raise PilotError(f"Set the dedicated {KEY_ENV} credential")
        new_key_hash = identity("phase1-key", api_key)
        new_callback_hash = identity("phase1-callback", args.callback_url)
        if key_hash is not None and (
            key_hash != new_key_hash or callback_hash != new_callback_hash or old_limit is None
        ):
            raise PilotError("Phase 1 cannot change its dedicated API key or callback after the first approval")
        if key_hash is None and (
            old_limit is not None
            or callback_hash is not None
            or db.execute("select 1 from int_scan_attempts limit 1").fetchall()
        ):
            raise PilotError("Phase 1 journal has existing attempts without its pinned key and callback")
        _verify_callback(args.callback_url)
        router = OpenRouter(api_key, models=PILOT_ROUTES, callback_url=args.callback_url)
        bound = bound_pilot(seal["windows"] * len(RUBRICS)) if args.use_verified_run_budget else None
        limit = _verify_key(router.key_info(), old_limit, bound)
        if bound is not None:
            db.execute("create table if not exists phase1_budget_check (checked_at timestamptz, full_run_bound_usd decimal(20,6))")
            db.execute("insert into phase1_budget_check values (current_timestamp,?)", [bound])
        db.execute(
            "update phase1_plan set key_hash=?,callback_hash=?,key_limit=?", [new_key_hash, new_callback_hash, limit]
        )
        db.execute("checkpoint")

        def checkpoint() -> None:
            """Flush each committed claim or outcome to the persistent journal."""
            db.execute("checkpoint")

        scanner = Scanner(db, models=PILOT_ROUTES, callback_url=args.callback_url, checkpoint=checkpoint)
        return {"dispatched": scanner.dispatch(router, args.snapshot, limit=MAX_ITEMS)}


def main(argv: Sequence[str] | None = None) -> None:
    """Run one pilot stage and print only sanitized errors and counts.

    :param argv: Arguments, or None for process arguments.
    """
    args = parse_args(argv)
    try:
        result = _plan(args) if args.stage == "plan" else _submit(args)
    except PilotError as error:
        sys.exit(str(error))
    except Exception:
        sys.exit("Phase 1 did not complete; inspect the sealed journal before any retry")
    print(encode(result))


if __name__ == "__main__":
    main()
