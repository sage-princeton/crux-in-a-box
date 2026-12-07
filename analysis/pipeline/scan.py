"""Plan offline, submit native batches, poll receipts, or export a scanner workspace."""

import argparse
import json
import os
from decimal import Decimal
from pathlib import Path

import duckdb

from .scan_catalog_config import RUBRICS, RUNS
from .scanner import HERE, Scanner
from .scanner_router import BATCH_MAX_ITEMS, ROUTES, OpenRouter


def main() -> None:
    """Expose offline stages and require explicit authorization to transmit source logs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    actions = parser.add_subparsers(dest="action", required=True)
    plan = actions.add_parser("plan")
    plan.add_argument("--silver", required=True, type=Path)
    plan.add_argument("--snapshot", required=True)
    prompt_source = plan.add_mutually_exclusive_group()
    prompt_source.add_argument("--prompts", type=Path, help="Directory of custom Markdown prompts (legacy format)")
    prompt_source.add_argument("--run", choices=RUNS, help="Run to look up in the offline prompt catalog")
    plan.add_argument("--rubric", choices=RUBRICS, help="Select one rubric; default: all catalog rubrics")
    plan.add_argument("--paper", type=Path, help="Private TOML paper context for a catalog run")
    dispatch = actions.add_parser("submit", aliases=["dispatch"], help="Submit queued work to OpenRouter batches")
    dispatch.add_argument("--snapshot", required=True)
    dispatch.add_argument("--ceiling-usd", required=True, type=Decimal)
    dispatch.add_argument(
        "--max-items",
        type=int,
        default=BATCH_MAX_ITEMS * len(ROUTES),
        help="Maximum new requests across all model batches in this invocation",
    )
    dispatch.add_argument("--allow-log-egress", action="store_true", required=True)
    poll = actions.add_parser("poll")
    poll.add_argument("--snapshot", required=True)
    export = actions.add_parser("export")
    export.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.action == "plan" and args.silver.resolve() == args.database.resolve():
        parser.error("The enrichment database must differ from the read-only Silver input")
    if args.action == "plan" and args.run is None and (args.rubric is not None or args.paper is not None):
        parser.error("--rubric and --paper require --run")
    if args.action != "plan" and not args.database.is_file():
        parser.error("Plan an enrichment database before executing other stages")
    if args.action in {"submit", "dispatch", "poll"} and not os.environ.get("OPENROUTER_API_KEY"):
        parser.error("Set OPENROUTER_API_KEY for dispatch or polling")
    with duckdb.connect(str(args.database)) as connection:
        scanner = Scanner(connection)
        result: dict[str, str | int]
        if args.action == "plan":
            if args.run is None:
                count = scanner.plan(args.silver, args.snapshot, args.prompts or HERE / "scan_prompts")
            else:
                try:
                    count = scanner.plan_catalog(
                        args.silver, args.snapshot, args.run, rubric=args.rubric, paper=args.paper
                    )
                except (OSError, ValueError):
                    parser.error("Could not plan the catalog run; check the Silver snapshot and any private paper TOML")
            result = {"work_items": count}
        elif args.action in {"submit", "dispatch"}:
            router = OpenRouter(os.environ["OPENROUTER_API_KEY"])
            result = {"dispatched": scanner.dispatch(router, args.snapshot, args.ceiling_usd, args.max_items)}
        elif args.action == "poll":
            router = OpenRouter(os.environ["OPENROUTER_API_KEY"])
            result = {"reconciled": scanner.reconcile(router, args.snapshot)}
        else:
            scanner.export(args.output)
            result = {"exported": str(args.output)}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
