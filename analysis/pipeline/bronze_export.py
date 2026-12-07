"""Archive original Langfuse pages and lossless observation Parquet using dlt."""

import gzip
import hashlib
import json
import logging
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import dlt
import pyarrow as arrow
from dlt.destinations import filesystem

from .langfuse_source import LangfuseSource
from .records import FIELDS, PROJECT_ID, Record, bronze_row, identity, multiset_digest
from .s3_store import S3Store
from .verification import inspect_parquet

COLUMNS: list[tuple[str, arrow.DataType]] = [
    ("source_row", arrow.int64()),
    ("project_id", arrow.string()),
    ("observation_id", arrow.string()),
    ("trace_id", arrow.string()),
    ("updated_at", arrow.string()),
    ("source_sha256", arrow.string()),
    ("source_json", arrow.large_string()),
]
SCHEMA = arrow.schema(COLUMNS)
logger = logging.getLogger(__name__)


class BronzeExport:
    """Publish bronze only after full-source and archive equality checks pass."""

    def __init__(self, source: LangfuseSource, store: S3Store, scratch: Path) -> None:
        """Bind one source snapshot and its artifact destination.

        :param source: Trusted Langfuse selection with a fixed time interval.
        :param store: Private S3 snapshot storage.
        :param scratch: Task-local dlt and verification working directory.
        """
        self.source, self.store, self.scratch = source, store, scratch
        self.identities: Counter[str] = Counter()
        self.payloads: Counter[str] = Counter()
        self.pages: list[Record] = []
        self.metadata_keys: set[str] = set()
        self.record_count = 0

    def _tables(self) -> Iterator[arrow.Table]:
        """Stream source pages into Arrow without modifying observation fields.

        :yields: Parquet-ready rows containing the complete original source JSON.
        :raises ValueError: Metadata keys changed after the source inventory.
        """
        for raw, page in self.source.pages(FIELDS, self.metadata_keys, 250):
            rows = []
            for record in page["data"]:
                if not set(record.get("metadata") or {}).issubset(self.metadata_keys):
                    raise ValueError("Metadata keys changed; restart to ensure full expansion")
                row = bronze_row(record, self.record_count)
                self.record_count += 1
                self.identities[identity(record)] += 1
                self.payloads[row["source_sha256"]] += 1
                rows.append(row)
            key = f"bronze/source_pages/{len(self.pages):06}.json.gz"
            self.store.put(key, gzip.compress(raw, mtime=0), "application/gzip")
            self.pages.append(
                {
                    "key": f"{self.store.prefix}/{key}",
                    "records": len(rows),
                    "response_sha256": hashlib.sha256(raw).hexdigest(),
                }
            )
            logger.info("Archived source page %d (%d observations)", len(self.pages), self.record_count)
            if rows:
                yield arrow.Table.from_pylist(rows, schema=SCHEMA)

    def run(self) -> Record:
        """Extract, load, verify, and publish a complete bronze manifest.

        :returns: Completion manifest with independent coverage and fidelity checks.
        :raises ValueError: Incomplete snapshot, moving source, or fidelity mismatch.
        """
        if self.store.keys("bronze/manifest.json"):
            manifest = self.store.get_json("bronze/manifest.json")
            if manifest["window"] != list(self.source.window):
                raise ValueError("Snapshot already exists for a different source interval")
            return manifest
        if self.store.keys("bronze/"):
            raise ValueError("Incomplete snapshot exists; choose a new snapshot ID")
        before, self.metadata_keys = self.source.inventory()
        count = self.source.count()
        if count != sum(before.values()) or not count:
            raise ValueError("Source inventory is empty or differs from Metrics API count")
        logger.info("Source inventory complete: %d records, %d metadata keys", count, len(self.metadata_keys))
        pipeline = dlt.pipeline(
            pipeline_name="langfuse_bronze",
            pipelines_dir=str(self.scratch / "dlt"),
            destination=filesystem(bucket_url=f"s3://{self.store.bucket}/{self.store.prefix}/bronze"),
            dataset_name="source",
        )
        pipeline.run(
            dlt.resource(self._tables(), name="observations", write_disposition="append"), loader_file_format="parquet"
        )
        keys = [key for key in self.store.keys("bronze/source/observations/") if key.endswith(".parquet")]
        archived = inspect_parquet(self.store.download(keys, self.scratch / "bronze"))
        after, _ = self.source.inventory()
        if not (before == after == self.identities == archived["identities"] and self.payloads == archived["payloads"]):
            raise ValueError("Source and bronze differ; completion manifest withheld")
        manifest = {
            "status": "complete",
            "project_id": PROJECT_ID,
            "run_slug": self.source.run_slug,
            "window": list(self.source.window),
            "fields": FIELDS,
            "metadata_keys": sorted(self.metadata_keys),
            "records": count,
            "metrics_records": count,
            "identity_digest": multiset_digest(before),
            "source_digest": archived["source_digest"],
            "parquet_keys": keys,
            "source_pages": self.pages,
            "fidelity": {"source_stable": True, "source_inventory_equal": True, "payload_multiset_equal": True},
        }
        self.store.put_json("bronze/manifest.json", manifest)
        logger.info("Bronze complete: %s", json.dumps({"records": count, "parquet_files": len(keys)}))
        return manifest
