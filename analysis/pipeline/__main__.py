"""Run the bronze export, silver deduplication, or both inside an AWS task."""

import argparse
import json
import logging
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

import boto3

from .bronze_export import BronzeExport
from .langfuse_source import LangfuseSource
from .s3_store import S3Store
from .silver_dataset import SilverDataset


def identifier(value: str) -> str:
    """Reject unsafe run/snapshot names before constructing storage paths.

    :param value: Caller-supplied run slug or snapshot identifier.
    :returns: The validated original value.
    :raises argparse.ArgumentTypeError: Value contains unsafe path characters.
    """
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", value):
        raise argparse.ArgumentTypeError("Use 1–80 letters, digits, underscores, dots, or hyphens")
    return value


def main() -> None:
    """Execute selected stages, reading credentials from SSM only when required."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["export", "dedupe", "all"])
    parser.add_argument("--run-slug", required=True, type=identifier)
    parser.add_argument("--snapshot", required=True, type=identifier)
    parser.add_argument("--from-time", default="2020-01-01T00:00:00Z")
    parser.add_argument("--to-time", required=True)
    args = parser.parse_args()
    start, end = (datetime.fromisoformat(value) for value in (args.from_time, args.to_time))
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        parser.error("Source interval must have timezone-aware increasing endpoints")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    store = S3Store(boto3.client("s3"), os.environ["ARTIFACT_BUCKET"], f"runs/{args.run_slug}/{args.snapshot}")
    with tempfile.TemporaryDirectory(prefix="crux-analysis-") as directory:
        scratch = Path(directory)
        if args.stage in {"export", "all"}:
            value = boto3.client("ssm").get_parameter(Name="/crux/system/env", WithDecryption=True)
            source = LangfuseSource.from_secrets(
                json.loads(value["Parameter"]["Value"]), args.run_slug, (args.from_time, args.to_time)
            )
            source.verify_project()
            BronzeExport(source, store, scratch / "export").run()
            shutil.rmtree(scratch / "export", ignore_errors=True)
        if args.stage in {"dedupe", "all"}:
            SilverDataset(store, scratch / "dedupe").run()
    print(json.dumps({"status": "complete", "stage": args.stage, "artifacts": f"s3://{store.bucket}/{store.prefix}/"}))


if __name__ == "__main__":
    main()
