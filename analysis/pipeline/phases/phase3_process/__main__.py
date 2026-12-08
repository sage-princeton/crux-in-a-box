"""Run the GET-only scanner consumer or publish dbt-checked artifacts."""

import argparse
import os
from pathlib import Path

import duckdb
from botocore.exceptions import BotoCoreError, ClientError

from ...scanner import Scanner, encode
from ...scanner_router import OpenRouter
from .consume import Consumer
from .export import publish
from .storage import open_storage


def main() -> None:
    """Parse the command, emit aggregate JSON and sanitize operational failures."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    consume = commands.add_parser("consume")
    export = commands.add_parser("export")
    for command in (consume, export):
        command.add_argument("--database", required=True, type=Path)
        command.add_argument("--snapshot", required=True)
    consume.add_argument("--storage", required=True)
    consume.add_argument("--offline", action="store_true")
    consume.add_argument("--recover-missed", action="store_true")
    export.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        if not args.database.is_file():
            raise ValueError("Scanner journal does not exist")
        if args.command == "consume":
            poller = None if args.offline else OpenRouter(os.environ.get("OPENROUTER_API_KEY", ""))
            with duckdb.connect(str(args.database)) as db:
                exists = db.execute("select 1 from scan_snapshot where snapshot_id=?", [args.snapshot]).fetchall()
                if not exists:
                    raise ValueError("Unknown scanner snapshot")
                report = Consumer(Scanner(db), args.snapshot, open_storage(args.storage), poller).run(
                    recover_missed=args.recover_missed
                )
        else:
            report = publish(args.database, args.snapshot, open_storage(args.output))
    except (OSError, ValueError, TypeError, RuntimeError, ArithmeticError, duckdb.Error, BotoCoreError, ClientError):
        parser.exit(
            1, f"Scanner Phase 3 {args.command} failed; verify the private journal, configuration and storage.\n"
        )
    print(encode(report))


if __name__ == "__main__":
    main()
