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
    command,
    create_bundle,
    read_archive_plan,
)


class StagePlan(ArchivePlan):
    """Persist the operator's plan, Run identity and retry state on the laptop."""

    run_slug: str
    status: NotRequired[str]
    receipt_uri: NotRequired[str]


class ArchiveStage:
    """Keep the local copy, archive plan and retry state together in a private directory."""

    def __init__(self, directory: Path, config: Mapping[str, str]) -> None:
        """Bind a staging directory to the configured Run and its storage settings.

        :param directory: Private directory on the laptop.
        :param config: Parsed operator workspace configuration.
        :raises ArchiveError: RUN_SLUG is missing or invalid.
        """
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

    def copy(self, plan_path: Path) -> None:
        """Copy the stopped Run, or resume an interrupted transfer.

        Reading the plan or resume state can raise ``OSError``, ``json.JSONDecodeError``, or ``KeyError``.

        :param plan_path: Operator-authored JSON with required workspace paths.
        :raises ArchiveError: The stage, plan or lock is invalid, or the transfer fails.
        """
        stage = self.directory
        if any((parent / ".git").exists() for parent in (stage.resolve(), *stage.resolve().parents)):
            raise ArchiveError("Choose a private staging directory outside Git checkouts.")
        supplied = json.loads(plan_path.read_text())
        selection = read_archive_plan(supplied)
        plan = StagePlan(**selection, run_slug=self.slug)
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
                filters = [f"--exclude={name}" for name in EXCLUDED_NAMES]
                filters.extend(f"--exclude=/{name}" for name in EXCLUDED)
                command(["bash", str(Path(__file__).with_name("copy_workspace.sh")), self.slug, str(stage), *filters])
            except (OSError, ArchiveError):
                self.set_status(plan, "copy_failed")
                raise ArchiveError(
                    "Copy failed. Check stopped services, SSH, rsync and free space, then retry copy."
                ) from None
            self.set_status(plan, "copied")

    def upload(self, scratch: Path) -> str:
        """Package the staged bytes, publish them, verify restoration and record the receipt.

        Local I/O, tar, and invalid metadata errors propagate after the failed operation is recorded.

        :param scratch: Private temporary directory for the bundle and verification.
        :returns: Verified remote receipt URI.
        :raises ArchiveError: The stage is incomplete or locking, storage or verification fails.
        :raises Exception: A publication error propagates after the stage records its retry status.
        """
        with self.lock():
            plan = self.read_plan()
            if plan.get("status") not in {"copied", "uploading", "upload_failed", "verified"}:
                raise ArchiveError("A completed workspace copy is required before upload.")
            self.set_status(plan, "uploading")
            try:
                handoff = read_archive_plan(plan)
                provenance = {}
                for key, name in (("software", "crux-provision.json"), ("provision", "crux-source.json")):
                    path = self.directory / "provenance" / name
                    if path.is_file() and not path.is_symlink():
                        provenance[key] = json.loads(path.read_text())
                create_bundle(
                    self.directory / "run",
                    scratch / "bundle.tar.gz",
                    handoff,
                    provenance,
                )
                uri = archive_workspace(Store(self.config), scratch)
            except Exception:
                self.set_status(plan, "upload_failed")
                raise
            self.set_status(plan, "verified", uri)
            return uri
