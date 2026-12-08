"""Run a bronze export, silver deduplication, or Silver v2 enrichment on AWS."""

import argparse
import json
import logging
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

import boto3

from .bronze_export import BronzeExport
from .langfuse_source import LangfuseSource
from .phase_cli import phase_arguments
from .s3_store import S3Store
from .silver_dataset import SilverDataset
from .silver_enrichment import SilverEnrichment


def main() -> None:
    """Execute selected stages, reading credentials from SSM only when required."""
    parser = argparse.ArgumentParser(description=__doc__)
    args = phase_arguments(parser)
    if args.stage != "enrich":
        start, end = (datetime.fromisoformat(value) for value in (args.from_time, args.to_time))
        if start.tzinfo is None or end.tzinfo is None or start >= end:
            parser.error("Source interval must have timezone-aware increasing endpoints")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    client = boto3.client("s3")
    store = S3Store(client, os.environ["ARTIFACT_BUCKET"], f"runs/{args.run_slug}/{args.snapshot}")
    artifacts = f"s3://{store.bucket}/{store.prefix}/"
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
        if args.stage == "enrich":
            output = S3Store(client, os.environ["SILVER_V2_BUCKET"], store.prefix)
            key = SilverEnrichment(store, output, scratch / "enrich").run()
            artifacts = f"s3://{output.bucket}/{key}"
    print(json.dumps({"status": "complete", "stage": args.stage, "artifacts": artifacts}))


if __name__ == "__main__":
    main()
