"""Private S3 artifact storage for one explicitly named run snapshot."""

import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .records import Record, encoded


class S3Store:
    """Read and publish snapshot objects without exposing their contents."""

    def __init__(self, client: Any, bucket: str, prefix: str) -> None:
        """Bind AWS dependencies and the snapshot namespace.

        :param client: Explicit boto3 S3 client, or an isolated test substitute.
        :param bucket: Private artifact bucket.
        :param prefix: Validated run/snapshot path.
        """
        self.client, self.bucket, self.prefix = client, bucket, prefix

    def keys(self, suffix: str) -> list[str]:
        """List object keys beneath a snapshot-relative prefix.

        :param suffix: Relative object prefix.
        :returns: Complete, sorted object keys.
        """
        pages = self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, Prefix=f"{self.prefix}/{suffix}"
        )
        return sorted(item["Key"] for page in pages for item in page.get("Contents", []))

    def put(self, suffix: str, body: bytes, content_type: str) -> None:
        """Upload bytes with an explicit checksum and private bucket encryption.

        :param suffix: Snapshot-relative destination.
        :param body: Exact bytes to preserve.
        :param content_type: Object content type.
        """
        self.client.put_object(
            Bucket=self.bucket,
            Key=f"{self.prefix}/{suffix}",
            Body=body,
            ContentType=content_type,
            ServerSideEncryption="AES256",
            ChecksumSHA256=base64.b64encode(hashlib.sha256(body).digest()).decode(),
        )

    def put_json(self, suffix: str, value: Record) -> None:
        """Publish a manifest or report as deterministic JSON.

        :param suffix: Snapshot-relative destination.
        :param value: JSON-compatible document without credentials.
        """
        self.put(suffix, encoded(value).encode(), "application/json")

    def get_json(self, suffix: str) -> Record:
        """Read a previously completed manifest.

        :param suffix: Snapshot-relative object name.
        :returns: Decoded JSON document.
        """
        response = self.client.get_object(Bucket=self.bucket, Key=f"{self.prefix}/{suffix}")
        return json.loads(response["Body"].read())

    def download(self, keys: list[str], directory: Path) -> list[str]:
        """Stage selected Parquet objects on the AWS task's scratch disk.

        :param keys: Exact object keys from a completed snapshot.
        :param directory: Task-local staging directory.
        :returns: Local paths in the same order as the supplied keys.
        """
        directory.mkdir(parents=True, exist_ok=True)
        paths = [str(directory / f"{number:06}.parquet") for number in range(len(keys))]
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda item: self.client.download_file(self.bucket, item[0], item[1]), zip(keys, paths)))
        return paths
