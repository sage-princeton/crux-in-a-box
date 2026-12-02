"""Stage workspace files and record progress for resumable archival."""

from __future__ import annotations

import fcntl
import json
import os
import re
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import NotRequired

from archive_store import Store, archive_workspace
from local_archive_utils import (
    EXCLUDED,
    EXCLUDED_NAMES,
    ArchiveError,
    ArchivePlan,
    SecretsFound,
    command,
    create_bundle,
    read_archive_plan,
    redact_files,
    scanner_config,
)


class StagePlan(ArchivePlan):
    """Persist the operator's plan, Run identity and retry state on the laptop."""

    run_slug: str
    status: NotRequired[str]
    receipt_uri: NotRequired[str]


def check_shared_detectors(plan: Mapping[str, object], *, staged: bool = False) -> None:
    """Require migration of legacy per-archive rules before copying or uploading.

    :param plan: Supplied archive plan or existing stage metadata.
    :param staged: Accept an empty detector list written by an older stage.
    :raises ArchiveError: A new plan declares per-archive rules or a legacy stage still selects them.
    """
    if "custom_detectors" in plan and not (staged and plan["custom_detectors"] == []):
        raise ArchiveError(
            "Move per-archive rules into archival/detectors.yml and remove custom_detectors from the plan and stage."
        )


def print_preview(listing: bytes) -> None:
    """Print the selected paths and regular-file counts and bytes by top-level directory.

    Malformed rsync records propagate a ``ValueError``.

    :param listing: Itemized rsync dry-run output for an empty receiver.
    """
    totals: dict[str, tuple[int, int]] = {}
    print("Selected paths under /srv/crux-run/")
    for line in listing.split(b"\n"):
        if not line.startswith(b"ENTRY|"):
            continue
        _, kind, length, raw_name = line.split(b"|", 3)
        name = os.fsdecode(raw_name)
        if name == "./":
            continue
        print(json.dumps(name))
        folder, slash, _ = name.partition("/")
        group = folder if slash else "."
        files, size = totals.get(group, (0, 0))
        if kind[1:2] == b"f":
            files += 1
            size += int(length)
        totals[group] = files, size
    print("\nRegular files\tUncompressed bytes\tTop-level directory")
    for group, (files, size) in sorted(totals.items()):
        print(files, size, json.dumps(group), sep="\t")
    print(sum(files for files, _ in totals.values()), sum(size for _, size in totals.values()), "TOTAL", sep="\t")


class ArchiveStage:
    """Keep the local copy, scan plan and retry state together in a private directory."""

    def __init__(self, directory: Path, config: Mapping[str, str], config_dir: Path) -> None:
        """Bind a staging directory to the configured Run and its storage settings.

        :param directory: Private directory on the laptop.
        :param config: Parsed operator workspace configuration.
        :param config_dir: Directory containing the generated workspace config and its companion secrets.
        :raises ArchiveError: RUN_SLUG is missing or invalid.
        """
        self.config_dir = config_dir
        self.directory = directory.absolute()
        self.config = config
        self.slug = config.get("RUN_SLUG", "")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", self.slug):
            raise ArchiveError("A valid RUN_SLUG is required.")

    @property
    def state_file(self) -> Path:
        """Return the path to the local operator plan and status.

        :returns: Path to the stage's ARCHIVE.json file.
        """
        return self.directory / "ARCHIVE.json"

    @contextmanager
    def lock(self) -> Iterator[None]:
        """Exclusively lock the operator-owned staging directory for this operation.

        Opening or locking the directory can also raise ``OSError``.

        :yields: Control to the caller while the directory lock is held.
        :raises ArchiveError: The directory is unsafe or another operation holds its lock.
        """
        stage = self.directory
        if stage.is_symlink() or stage.stat().st_uid != os.getuid() or stage.stat().st_mode & 0o077:
            raise ArchiveError("Use an operator-owned private staging directory (mode 0700).")
        fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ArchiveError("Another archive command is using this staging directory.") from None
            yield
        finally:
            os.close(fd)

    def read_plan(self) -> StagePlan:
        """Read the operator plan and its latest state from the staging directory.

        File access and JSON decoding errors propagate from the state file.

        :returns: Staged archive settings and progress for this Run.
        :raises ArchiveError: The state file is missing, is a link, has invalid required paths or identifies another Run.
        """
        if self.state_file.is_symlink() or not self.state_file.is_file():
            raise ArchiveError("Expected an archive staging directory with a local ARCHIVE.json.")
        plan: StagePlan = json.loads(self.state_file.read_text())
        read_archive_plan(plan)
        check_shared_detectors(plan, staged=True)
        if plan.get("run_slug") != self.slug:
            raise ArchiveError("Staged workspace belongs to a different RUN_SLUG.")
        return plan

    def set_status(self, plan: StagePlan, status: str, receipt: str | None = None) -> None:
        """Atomically record a phase and optional verified receipt in ARCHIVE.json.

        Writing or replacing the state file can raise ``OSError``.

        :param plan: Operator settings updated in memory and written to the state file.
        :param status: Current archival phase.
        :param receipt: Remote receipt URI after verification.
        """
        plan["status"] = status
        plan.pop("receipt_uri", None)
        if receipt:
            plan["receipt_uri"] = receipt
        with tempfile.NamedTemporaryFile(mode="w", dir=self.directory, delete=False) as stream:
            json.dump(plan, stream, indent=2)
            stream.write("\n")
        os.replace(stream.name, self.state_file)

    def copy(self, plan_path: Path, *, dry_run: bool = False) -> None:
        """Copy the stopped Run, or resume an interrupted copy before redaction.

        Reading the plan or resume state can raise ``OSError``, ``json.JSONDecodeError``, or ``KeyError``.

        :param plan_path: Operator-authored JSON with required paths and optional copy settings.
        :param dry_run: List selected source paths and sizes using an empty temporary receiver.
        :raises ArchiveError: The stage, plan or lock is invalid, or the transfer fails.
        """
        stage = self.directory
        if any((parent / ".git").exists() for parent in (stage.resolve(), *stage.resolve().parents)):
            raise ArchiveError("Choose a private staging directory outside Git checkouts.")
        supplied = json.loads(plan_path.read_text())
        selection = read_archive_plan(supplied)
        check_shared_detectors(supplied)
        plan = StagePlan(**selection, run_slug=self.slug)
        box_root = Path("/srv/crux-run")
        filters = [f"--exclude={name}" for name in EXCLUDED_NAMES]
        filters.extend(f"--exclude=/{name}" for name in (*EXCLUDED, *selection.get("excluded_paths", [])))
        transfer = ["bash", str(Path(__file__).with_name("copy_workspace.sh")), self.slug, str(stage), str(box_root)]
        if dry_run:
            print_preview(command([*transfer, "--dry-run", *filters]).stdout)
            return
        stage.mkdir(mode=0o700, exist_ok=True)
        with self.lock():
            if any(stage.iterdir()):
                previous = self.read_plan()
                if read_archive_plan(previous) != selection:
                    raise ArchiveError("Stage already has a different plan. Use a new staging directory.")
                if previous["status"] not in ("copying", "copy_failed"):
                    return
            self.set_status(plan, "copying")
            try:
                for name in ("run", "provenance"):
                    path = stage / name
                    if path.is_symlink():
                        raise ArchiveError("Unsafe staging directory.")
                    path.mkdir(exist_ok=True)
                command([*transfer, *filters])
                if selection.get("portable_symlinks"):
                    make_links_relative(stage / "run", box_root)
            except (OSError, ArchiveError):
                self.set_status(plan, "copy_failed")
                raise ArchiveError(
                    "Copy failed. Check stopped services, SSH, rsync and free space, then retry copy."
                ) from None
            self.set_status(plan, "copied")

    def detectors(self) -> bytes:
        """Load the run and system credentials for exact matching during this scan.

        :returns: An in-memory native detector configuration.
        :raises ArchiveError: Either credential source, AWS configuration or shared rules are unavailable.
        """
        profile, region = (self.config.get(key) for key in ("AWS_PROFILE", "AWS_REGION"))
        if not profile or not region:
            raise ArchiveError("Secret scanning requires AWS_PROFILE and AWS_REGION.")
        try:
            # AE-417 tracks cloud backups and managed run secrets: https://linear.app/agent-evals/issue/AE-417
            run = json.loads((self.config_dir / f"run-secrets-{self.slug}.json").read_text())
            response = command(
                [
                    "aws",
                    "--profile",
                    profile,
                    "--region",
                    region,
                    "--no-cli-pager",
                    "--output",
                    "json",
                    "ssm",
                    "get-parameter",
                    "--name",
                    "/crux/system/env",
                    "--with-decryption",
                ]
            ).stdout
            system = json.loads(json.loads(response)["Parameter"]["Value"])
        except (ArchiveError, KeyError, OSError, ValueError, TypeError):
            raise ArchiveError(
                "Cannot read run-secrets-<slug>.json or decrypt /crux/system/env. Check both sources."
            ) from None

        values = []
        for source in (run, system):
            if not isinstance(source, dict) or not source:
                raise ArchiveError("Expected a nonempty credential object.")
            for key, value in source.items():
                if not isinstance(value, str):
                    raise ArchiveError("Expected string credential values.")
                if value and key not in {"AGENTRQ_WORKSPACE_ID", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_BASE_URL"}:
                    values.append(value)
        return scanner_config(values)

    def redact(self) -> None:
        """Review working-file findings in trufflehog-redactor and retain the mandatory rescan.

        Reading the staged plan can raise ``OSError`` or ``json.JSONDecodeError``.

        :raises ArchiveError: The stage cannot be locked, is not awaiting redaction, or the redactor fails.
        """
        with self.lock():
            plan = self.read_plan()
            if plan.get("status") != "redaction_required":
                raise ArchiveError("Run upload first to scan the staged archive.")
            redact_files(self.directory / "run", self.detectors())

    def upload(self, scratch: Path) -> str:
        """Rescan the staged bytes, publish them, verify restoration and record the receipt.

        Local I/O, tar, and invalid metadata errors propagate after the failed operation is recorded.

        :param scratch: Private temporary directory for the bundle and verification.
        :returns: Verified remote receipt URI.
        :raises SecretsFound: A staged file or Git object needs redaction before upload.
        :raises ArchiveError: The stage is incomplete or locking, scanning, storage or verification fails.
        :raises Exception: A scan or publication error propagates after the stage records its retry status.
        """
        with self.lock():
            plan = self.read_plan()
            if plan.get("status") not in {
                "copied",
                "scanning",
                "scan_failed",
                "redaction_required",
                "uploading",
                "upload_failed",
                "verified",
            }:
                raise ArchiveError("A completed workspace copy is required before upload.")
            self.set_status(plan, "scanning")
            try:
                handoff = read_archive_plan(plan)
                provenance = {}
                for key, name in (("software", "crux-provision.json"), ("provision", "crux-source.json")):
                    path = self.directory / "provenance" / name
                    if path.is_file() and not path.is_symlink():
                        provenance[key] = json.loads(path.read_text())
                provenance["scanner"] = command(["trufflehog", "--version"]).stdout.decode().strip()
                create_bundle(
                    self.directory / "run",
                    scratch / "bundle.tar.gz",
                    handoff,
                    provenance,
                    self.detectors(),
                )
            except SecretsFound:
                self.set_status(plan, "redaction_required")
                raise
            except Exception:
                self.set_status(plan, "scan_failed")
                raise
            self.set_status(plan, "uploading")
            try:
                uri = archive_workspace(Store(self.config), scratch)
            except Exception:
                self.set_status(plan, "upload_failed")
                raise
            self.set_status(plan, "verified", uri)
            return uri


def make_links_relative(root: Path, box_root: Path) -> None:
    """Relocate absolute in-Run symlinks in the private stage after transfer verification.

    Link access and replacement errors propagate as ``OSError``.

    :param root: Local Run directory containing the copied links.
    :param box_root: Absolute source directory used by rsync on the Box.
    """
    for link in root.rglob("*"):
        if link.is_symlink():
            target = link.readlink()
            if target.is_relative_to(box_root) and ".." not in target.parts:
                relative_target = os.path.relpath(root / target.relative_to(box_root), link.parent)
                link.unlink()
                link.symlink_to(relative_target)
