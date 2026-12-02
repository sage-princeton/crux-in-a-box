"""Publish compressed workspace archives and verify their versioned S3 receipts."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from local_archive_utils import ArchiveError, command, digest, restore


class BundleVersion(TypedDict):
    """Describe the object and checksum needed to verify a downloaded S3 version."""

    bucket: str
    key: str
    sha256: str
    version_id: NotRequired[str]


class ArchiveReceipt(BundleVersion):
    """Record the verified immutable object version, size and originating Run."""

    version: int
    run_slug: str
    bytes: int
    restoration_verified: bool


class Store:
    """Store a run's content-addressed bundles and receipts in its main account."""

    def __init__(self, config: Mapping[str, str]) -> None:
        """Resolve the archive bucket from the operator profile, AWS region and workspace slug.

        An unreadable identity response propagates a JSON decoding error or a missing account key.

        :param config: Parsed workspace configuration.
        :raises ArchiveError: The configuration is incomplete, AWS rejects the lookup or the account is auxiliary.
        """
        self.profile, self.region, self.slug = (
            config.get(key, "") for key in ("AWS_PROFILE", "AWS_REGION", "RUN_SLUG")
        )
        if not self.profile or not self.region or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", self.slug):
            raise ArchiveError("Archival requires AWS_PROFILE, AWS_REGION and a valid RUN_SLUG in the config.")
        self.account = self.aws("sts", "get-caller-identity")["Account"]
        if self.account == config.get("AUX_RESOURCE_ACCOUNT_ID"):
            raise ArchiveError("The archive must live in the main account, outside the auxiliary sweep.")
        self.bucket = f"crux-run-archives-{self.account}-{self.region}"

    def aws(self, *args: str) -> dict[str, Any]:
        """Call AWS with the explicit profile and region and decode its JSON result.

        AWS CLI failures propagate as ``ArchiveError`` and malformed responses as ``json.JSONDecodeError``.

        :param *args: Operation arguments.
        :returns: The AWS response object, or an empty dictionary if the command emits no output.
        """
        output = command(
            ["aws", "--profile", self.profile, "--region", self.region, "--no-cli-pager", "--output", "json", *args]
        ).stdout
        response: dict[str, Any] = json.loads(output) if output.strip() else {}
        return response

    def ensure_bucket(self) -> None:
        """Create or harden the private, versioned, encrypted archive bucket.

        :raises ArchiveError: An AWS operation fails or versioning is not enabled after configuration.
        """
        owned = {item["Name"] for item in self.aws("s3api", "list-buckets")["Buckets"]}
        if self.bucket not in owned:
            options = (
                []
                if self.region == "us-east-1"
                else ["--create-bucket-configuration", f"LocationConstraint={self.region}"]
            )
            self.aws("s3api", "create-bucket", "--bucket", self.bucket, *options)
        self.aws(
            "s3api",
            "put-public-access-block",
            "--bucket",
            self.bucket,
            "--public-access-block-configuration",
            "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true",
        )
        self.aws(
            "s3api",
            "put-bucket-ownership-controls",
            "--bucket",
            self.bucket,
            "--ownership-controls",
            json.dumps({"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]}),
        )
        self.aws(
            "s3api", "put-bucket-versioning", "--bucket", self.bucket, "--versioning-configuration", "Status=Enabled"
        )
        self.aws(
            "s3api",
            "put-bucket-encryption",
            "--bucket",
            self.bucket,
            "--server-side-encryption-configuration",
            json.dumps({"Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]}),
        )
        policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Deny",
                    "Principal": "*",
                    "Action": "s3:*",
                    "Resource": [f"arn:aws:s3:::{self.bucket}", f"arn:aws:s3:::{self.bucket}/*"],
                    "Condition": {"Bool": {"aws:SecureTransport": "false"}},
                }
            ],
        }
        self.aws("s3api", "put-bucket-policy", "--bucket", self.bucket, "--policy", json.dumps(policy))
        if self.aws("s3api", "get-bucket-versioning", "--bucket", self.bucket).get("Status") != "Enabled":
            raise ArchiveError("Archive bucket versioning is not enabled.")

    def download(self, receipt: BundleVersion, destination: Path) -> None:
        """Download the exact archived object version and verify its checksum.

        Missing receipt fields propagate as ``KeyError`` and file access failures as ``OSError``.

        :param receipt: Remote object version and expected checksum.
        :param destination: Local file path where the downloaded bundle is written.
        :raises ArchiveError: The receipt lacks an allowed bucket, key or version, the download fails, or the hashes differ.
        """
        if receipt["bucket"] != self.bucket or not receipt["key"].startswith("runs/") or not receipt.get("version_id"):
            raise ArchiveError("Receipt must reference an immutable version in this main account's archive bucket.")
        self.aws(
            "s3api",
            "get-object",
            "--bucket",
            self.bucket,
            "--key",
            receipt["key"],
            "--version-id",
            receipt["version_id"],
            str(destination),
        )
        if digest(destination) != receipt["sha256"]:
            raise ArchiveError("Downloaded archive checksum differs from the receipt.")


def archive_prefix(uri: str) -> tuple[str, str]:
    """Validate one exact archive directory, excluding wildcard grants.

    :param uri: S3 URI ending in ``runs/slug/archive-id/``.
    :returns: Bucket and key prefix.
    :raises ArchiveError: The URI does not select a single archive directory.
    """
    match = re.fullmatch(r"s3://([a-z0-9.-]+)/runs/([A-Za-z0-9-]+)/([A-Za-z0-9-]+)/?", uri)
    if not match:
        raise ArchiveError("ARCHIVE_READ_URIS must contain exact s3://bucket/runs/slug/archive-id/ directories.")
    return match[1], f"runs/{match[2]}/{match[3]}/"


def grant_read(config: Mapping[str, str]) -> None:
    """Grant the selected archive prefixes or revoke prior access for an explicit empty selection.

    :param config: Workspace settings with optional comma-separated ARCHIVE_READ_URIS.
    :raises ArchiveError: A selector, account or dedicated role is invalid, or an AWS request fails.
    """
    selectors = config.get("ARCHIVE_READ_URIS", "").strip()
    if "ARCHIVE_READ_URIS" not in config:
        return
    prefixes = [archive_prefix(uri.strip()) for uri in selectors.split(",")] if selectors else []
    store = Store(config)
    if any(bucket != store.bucket for bucket, _ in prefixes):
        raise ArchiveError("Selected archives must be in this main account and region's archive bucket.")
    role = f"crux-run-{store.slug}"
    profile = store.aws("iam", "get-instance-profile", "--instance-profile-name", role)["InstanceProfile"]
    if [item["RoleName"] for item in profile["Roles"]] != [role]:
        raise ArchiveError(f"Instance profile {role} must contain only its dedicated role of the same name.")
    if not prefixes:
        existing = store.aws("iam", "list-role-policies", "--role-name", role)
        if "read-run-archives" in existing["PolicyNames"]:
            store.aws("iam", "delete-role-policy", "--role-name", role, "--policy-name", "read-run-archives")
        return
    statements = [
        {
            "Effect": "Allow",
            "Action": ["s3:GetObject", "s3:GetObjectVersion"],
            "Resource": [f"arn:aws:s3:::{bucket}/{prefix}*" for bucket, prefix in prefixes],
        },
        {
            "Effect": "Allow",
            "Action": "s3:ListBucket",
            "Resource": f"arn:aws:s3:::{store.bucket}",
            "Condition": {"StringLike": {"s3:prefix": [prefix + "*" for _, prefix in prefixes]}},
        },
    ]
    store.aws(
        "iam",
        "put-role-policy",
        "--role-name",
        role,
        "--policy-name",
        "read-run-archives",
        "--policy-document",
        json.dumps({"Version": "2012-10-17", "Statement": statements}),
    )


def read_receipt(store: Store, uri: str, directory: Path) -> ArchiveReceipt:
    """Download an S3 receipt into temporary storage, never a persistent local copy.

    Reading the downloaded receipt can raise ``OSError`` or ``json.JSONDecodeError``.

    :param store: Authenticated main-account store.
    :param uri: Receipt S3 URI printed by upload.
    :param directory: Temporary working directory.
    :returns: Parsed receipt.
    :raises ArchiveError: The URI is outside the configured bucket, is malformed, or cannot be downloaded.
    """
    match = re.fullmatch(r"s3://([^/]+)/(runs/[A-Za-z0-9-]+/[A-Za-z0-9-]+/receipt.json)", uri)
    if not match or match[1] != store.bucket:
        raise ArchiveError("Receipt must be an S3 receipt URI in this main account's archive bucket.")
    path = directory / "receipt.json"
    store.aws("s3api", "get-object", "--bucket", store.bucket, "--key", match[2], str(path))
    receipt: ArchiveReceipt = json.loads(path.read_text())
    return receipt


def has_object(store: Store, key: str) -> bool:
    """Return whether the exact S3 key exists, propagating permission failures.

    A failed S3 listing propagates the store’s ``ArchiveError``.

    :param store: Authenticated archive store.
    :param key: Full object key.
    :returns: True when the listing contains the full key.
    """
    listing = store.aws("s3api", "list-objects-v2", "--bucket", store.bucket, "--prefix", key, "--max-keys", "1")
    return any(item["Key"] == key for item in listing.get("Contents", []))


def publish_once(store: Store, key: str, path: Path) -> None:
    """Publish a local file once, including bundles that need multipart upload.

    Reading the source and writing temporary part files can raise ``OSError``.

    :param store: Authenticated archive store.
    :param key: Immutable destination key derived from the archive digest.
    :param path: File to publish.
    :raises ArchiveError: The initial S3 lookup fails, or publication fails without another writer creating the key.
    :raises BaseException: A multipart upload is interrupted or fails. The incomplete upload is aborted.
    """
    if has_object(store, key):
        return
    target = ["--bucket", store.bucket, "--key", key]
    try:
        if path.stat().st_size <= 64 * 1024**2:
            store.aws("s3api", "put-object", *target, "--if-none-match", "*", "--body", str(path))
            return
        upload_id = store.aws("s3api", "create-multipart-upload", *target)["UploadId"]
        parts: list[dict[str, str | int]] = []
        part_size = max(64 * 1024**2, (path.stat().st_size + 9999) // 10000)
        part = path.parent / "upload-part"
        try:
            with path.open("rb") as stream:
                while data := stream.read(part_size):
                    part.write_bytes(data)
                    number = len(parts) + 1
                    result = store.aws(
                        "s3api",
                        "upload-part",
                        *target,
                        "--upload-id",
                        upload_id,
                        "--part-number",
                        str(number),
                        "--body",
                        str(part),
                    )
                    parts.append({"ETag": result["ETag"], "PartNumber": number})
            plan = path.parent / "multipart.json"
            plan.write_text(json.dumps({"Parts": parts}))
            store.aws(
                "s3api",
                "complete-multipart-upload",
                *target,
                "--upload-id",
                upload_id,
                "--if-none-match",
                "*",
                "--multipart-upload",
                "file://" + str(plan),
            )
        except BaseException:
            store.aws("s3api", "abort-multipart-upload", *target, "--upload-id", upload_id)
            raise
    except ArchiveError:
        if not has_object(store, key):
            raise


def archive_workspace(store: Store, directory: Path) -> str:
    """Publish a freshly scanned bundle and verify its exact stored version.

    File and tar errors propagate. Invalid metadata may raise ``ValueError`` or ``KeyError``.

    :param store: Authenticated destination.
    :param directory: Private workspace containing the bundle.
    :returns: Reusable S3 receipt URI.
    :raises ArchiveError: Publishing fails, the stored version differs or restoration cannot be verified.
    """
    bundle = directory / "bundle.tar.gz"
    checksum = digest(bundle)
    prefix = f"runs/{store.slug}/{checksum}/"
    key = prefix + "bundle.tar.gz"
    store.ensure_bucket()
    publish_once(store, key, bundle)
    head = store.aws("s3api", "head-object", "--bucket", store.bucket, "--key", key)
    if head.get("ContentLength") != bundle.stat().st_size or head.get("VersionId") in (None, "", "null"):
        raise ArchiveError("Archive size/version verification failed.")
    receipt: ArchiveReceipt = {
        "version": 1,
        "bucket": store.bucket,
        "run_slug": store.slug,
        "key": key,
        "version_id": head["VersionId"],
        "sha256": checksum,
        "bytes": bundle.stat().st_size,
        "restoration_verified": True,
    }
    store.download(receipt, directory / "downloaded.tar.gz")
    restore(directory / "downloaded.tar.gz", directory / "verified")
    receipt_key = prefix + "receipt.json"
    path = directory / "new-receipt.json"
    path.write_text(json.dumps(receipt, sort_keys=True))
    publish_once(store, receipt_key, path)
    uri = f"s3://{store.bucket}/{receipt_key}"
    if read_receipt(store, uri, directory) != receipt:
        raise ArchiveError("S3 receipt differs from the verified bundle.")
    return uri


def restore_receipt(store: Store, uri: str, directory: Path, destination: Path) -> None:
    """Verify the receipt belongs to this Run and restore the exact object version.

    I/O and tar errors propagate, as do decoding errors and missing fields in the receipt or manifest.

    :param store: Archive bucket for the configured Run.
    :param uri: Remote receipt printed by upload.
    :param directory: Temporary space for downloads.
    :param destination: New directory receiving the verified tree.
    :raises ArchiveError: The receipt belongs to another Run, or the download or verified restore fails.
    """
    receipt = read_receipt(store, uri, directory)
    expected = f"s3://{store.bucket}/" + receipt["key"].removesuffix("bundle.tar.gz") + "receipt.json"
    if (
        expected != uri
        or receipt["run_slug"] != store.slug
        or not receipt["key"].startswith(f"runs/{store.slug}/")
        or not receipt["restoration_verified"]
    ):
        raise ArchiveError("Receipt does not identify a verified archive for this workspace.")
    bundle = directory / "bundle.tar.gz"
    store.download(receipt, bundle)
    restore(bundle, destination)
