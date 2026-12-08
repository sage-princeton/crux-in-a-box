"""Share numbered phase arguments between the job launcher and container CLI."""

import argparse
import re

PHASE_NAMES = {"1": "export", "2": "dedupe", "3": "enrich"}


def identifier(value: str) -> str:
    """Reject unsafe run/snapshot names before constructing storage paths.

    :param value: Caller-supplied run slug or snapshot identifier.
    :returns: The validated original value.
    :raises argparse.ArgumentTypeError: Value contains unsafe path characters.
    """
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", value):
        raise argparse.ArgumentTypeError("Use 1–80 letters, digits, underscores, dots, or hyphens")
    return value


def phase_arguments(parser: argparse.ArgumentParser) -> argparse.Namespace:
    """Parse phase selections and normalize legacy names to the existing stage protocol.

    :param parser: Launcher or container argument parser.
    :returns: Validated arguments with a canonical legacy stage name.
    """
    parser.add_argument(
        "stage",
        choices=[*PHASE_NAMES, *PHASE_NAMES.values(), "all"],
        help="1: Bronze export; 2: Silver dedupe; 3: Silver v2 enrichment; all: phases 1 and 2",
    )
    parser.add_argument("--run-slug", required=True, type=identifier)
    parser.add_argument("--snapshot", required=True, type=identifier)
    parser.add_argument("--from-time", default="2020-01-01T00:00:00Z")
    parser.add_argument("--to-time")
    args = parser.parse_args()
    args.stage = PHASE_NAMES.get(args.stage, args.stage)
    if args.stage != "enrich" and not args.to_time:
        parser.error("--to-time is required unless running phase 3 (enrich)")
    return args
