#!/usr/bin/env python3
"""Copy a stopped workspace to the laptop, scan locally and store a verified S3 version.

Usage from this directory::

    python archive_workspace.py copy CONFIG --plan PLAN.json --dry-run
    python archive_workspace.py copy CONFIG NEW_STAGE --plan PLAN.json
    python archive_workspace.py redact CONFIG STAGE  # if upload requests redaction
    python archive_workspace.py upload CONFIG STAGE
    python archive_workspace.py verify CONFIG RECEIPT_URI
    python archive_workspace.py restore CONFIG RECEIPT_URI NEW_DIRECTORY

See ``README.md`` for redaction, retry and provisioning instructions.
"""

from __future__ import annotations

import argparse
import os
import sys
import tarfile
import tempfile
from collections.abc import Sequence
from pathlib import Path

from archive_stage import ArchiveStage
from archive_store import Store, grant_read, restore_receipt
from local_archive_utils import ArchiveError


def load_config(path: Path) -> dict[str, str]:
    """Read literal workspace settings with the last value winning.

    File access errors propagate as ``OSError``.

    :param path: Workspace configuration file.
    :returns: Setting names and their literal values.
    """
    config = {}
    for line in path.read_text().splitlines():
        key, separator, value = line.partition("#")[0].partition("=")
        if separator:
            config[key.strip()] = value.strip()
    return config


def parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the operator's action and its required paths or receipt URI.

    Argparse exits with ``SystemExit`` for help or invalid arguments.

    :param argv: Optional command-line argument sequence.
    :returns: Arguments for the selected operation.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("copy", "redact", "upload", "verify", "restore", "grant-read"):
        action = actions.add_parser(name)
        action.add_argument("config", type=Path)
        if name in ("redact", "upload"):
            action.add_argument("stage", type=Path)
        if name == "copy":
            action.add_argument("stage", type=Path, nargs="?")
            action.add_argument("--dry-run", action="store_true", help="list paths and sizes without staging files")
            action.add_argument("--plan", type=Path, required=True)
        if name in ("verify", "restore"):
            action.add_argument("receipt")
        if name == "restore":
            action.add_argument("destination", type=Path)
    args = parser.parse_args(argv)
    if args.action == "copy" and not args.dry_run and args.stage is None:
        parser.error("copy requires a staging directory unless --dry-run is set")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    """Execute the manual operator command.

    Argument parsing exits with ``SystemExit`` for help or invalid arguments.

    :param argv: Optional command-line arguments.
    :returns: Process status, zero on success.
    """
    os.umask(0o077)
    args = parse_arguments(argv)
    try:
        config = load_config(args.config)
        if args.action == "redact":
            ArchiveStage(args.stage, config, args.config.parent).redact()
            return 0
        if args.action == "grant-read":
            grant_read(config)
            return 0
        with tempfile.TemporaryDirectory(prefix="crux-archive-") as temp:
            directory = Path(temp)
            if args.action == "copy":
                stage = directory if args.dry_run else args.stage
                ArchiveStage(stage, config, args.config.parent).copy(args.plan, dry_run=args.dry_run)
            elif args.action == "upload":
                print(ArchiveStage(args.stage, config, args.config.parent).upload(directory))
            else:
                restore_receipt(
                    Store(config), args.receipt, directory, getattr(args, "destination", directory / "verified")
                )
    except (ArchiveError, OSError, KeyError, ValueError, TypeError, tarfile.TarError) as exc:
        print(
            str(exc) if isinstance(exc, ArchiveError) else "Invalid archive, destination or configuration.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
