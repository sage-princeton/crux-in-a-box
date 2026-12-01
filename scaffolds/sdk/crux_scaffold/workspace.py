from __future__ import annotations  # noqa: D100  # TODO(AE-392)

import asyncio
import os
import signal
import stat
import subprocess
import threading
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from crux_scaffold.errors import InvalidDropInError, ToolError
from crux_scaffold.usage import Budget, UsageLedger

if TYPE_CHECKING:
    from crux_scaffold.resources import ResourceMonitor
    from crux_scaffold.steering import Steering
    from crux_scaffold.telemetry import Telemetry

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv"}
MAX_LISTED = 500
MAX_OUTPUT_CHARS = 20_000
JOBS_DIR = ".jobs"

Sleep = Callable[[float], Awaitable[None]]
Clock = Callable[[], datetime]


# docstr-coverage:excused `TODO(AE-392): document utc_now.`
def utc_now() -> datetime:
    return datetime.now(UTC)


def shell_result(status: int | str, output: str) -> str:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
    """The shell tools' text: the exit status line, then the last MAX_OUTPUT_CHARS of the combined output."""
    if len(output) > MAX_OUTPUT_CHARS:
        output = f"... {len(output) - MAX_OUTPUT_CHARS} earlier characters omitted\n" + output[-MAX_OUTPUT_CHARS:]
    return f"exit_code={status}\n{output}"


def timed_out(timeout_seconds: float, output: str) -> str:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
    """The status line leads, so prefix checks fail, and closes the output read before the kill, so tails show it."""
    newline = "\n" if output and not output.endswith("\n") else ""
    return (
        shell_result(f"timeout after {timeout_seconds:g}s", output)
        + f"{newline}killed at the {timeout_seconds:g}s timeout"
    )


# TODO: add runtime monitoring guardrails, especially for write_file and run_shell.
@dataclass
class Workspace:
    """The agents' working directory. File tools are confined to it; shell commands start in it, unsandboxed."""

    root: Path

    # docstr-coverage:excused `TODO(AE-392): document resolve.`
    def resolve(self, rel: str) -> Path:
        root = self.root.resolve()
        path = (root / rel).resolve()
        if path != root and root not in path.parents:
            raise ToolError(f"{rel} is outside the workspace")
        return path

    # docstr-coverage:excused `TODO(AE-392): document read_file.`
    def read_file(self, rel: str) -> str:
        path = self.resolve(rel)
        if not path.is_file():
            raise ToolError(f"{rel} is not a file")
        return path.read_text()

    # docstr-coverage:excused `TODO(AE-392): document read_bytes.`
    def read_bytes(self, rel: str) -> bytes:
        path = self.resolve(rel)
        if not path.is_file():
            raise ToolError(f"{rel} is not a file")
        return path.read_bytes()

    # docstr-coverage:excused `TODO(AE-392): document write_file.`
    def write_file(self, rel: str, content: str) -> str:
        path = self.resolve(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return f"wrote {len(content)} characters to {rel}"

    # docstr-coverage:excused `TODO(AE-392): document list_files.`
    def list_files(self, rel: str) -> str:
        base = self.resolve(rel)
        if not base.is_dir():
            raise ToolError(f"{rel} is not a directory")
        root = self.root.resolve()
        found: list[str] = []
        for path in sorted(base.rglob("*")):
            relative = path.relative_to(root)
            if any(part in SKIP_DIRS for part in relative.parts) or not path.is_file():
                continue
            found.append(str(relative))
            if len(found) == MAX_LISTED:
                found.append(f"... truncated at {MAX_LISTED} files")
                break
        return "\n".join(found)

    # docstr-coverage:excused `TODO(AE-392): document run_shell.`
    def run_shell(self, command: str, timeout_seconds: float) -> str:
        process = subprocess.Popen(
            ["bash", "-c", command],
            cwd=self.root,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        try:
            output, _ = process.communicate(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            output, _ = process.communicate()  # a retried communicate keeps what was read before the timeout
            return timed_out(timeout_seconds, output)
        return shell_result(process.returncode, output)

    # docstr-coverage:excused `TODO(AE-392): document run_shell_async.`
    async def run_shell_async(self, command: str, timeout_seconds: float) -> str:
        process = await asyncio.create_subprocess_exec(
            "bash",
            "-c",
            command,
            cwd=self.root,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
        output = bytearray()

        # docstr-coverage:excused `TODO(AE-392): document collect.`
        async def collect() -> None:  # reads into output as it arrives, so a timeout keeps what was read
            while chunk := await process.stdout.read(65536):  # type: ignore[union-attr]  # TODO(AE-394)
                output.extend(chunk)
            await process.wait()

        try:
            await asyncio.wait_for(collect(), timeout=timeout_seconds)
        except (TimeoutError, asyncio.CancelledError) as exc:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            output.extend((await process.communicate())[0])
            if isinstance(exc, asyncio.CancelledError):
                raise
            return timed_out(timeout_seconds, output.decode(errors="replace"))
        return shell_result(process.returncode, output.decode(errors="replace"))  # type: ignore[arg-type]  # TODO(AE-394)

    def run_background(self, command: str) -> str:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
        """Start a detached job that outlives the call and any timeout; its output and exit code go to a log."""
        jobs = self.resolve(JOBS_DIR)
        jobs.mkdir(exist_ok=True)
        (jobs / ".gitignore").write_text("*\n")
        name = f"{utc_now():%Y%m%dT%H%M%S.%fZ}.log"
        log = f"{JOBS_DIR}/{name}"
        with (jobs / name).open("ab") as stream:
            stream.write(f"$ {command}\n".encode())
            stream.flush()
            process = subprocess.Popen(
                ["bash", "-c", 'bash -c "$1"; echo "exit_code=$?"', "bash", command],
                cwd=self.root,
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        threading.Thread(target=process.wait, daemon=True).start()  # reap it, so kill -0 fails once it ends
        return (
            f"started background job pid={process.pid} log={log}\n"
            f"running? kill -0 {process.pid} (succeeds while it runs)\n"
            f"output: tail -n 50 {log} (ends with exit_code=<n> when it finishes)\n"
            f"stop: kill -- -{process.pid}"
        )


class ReviewWorkspace(Workspace):
    """A fresh, read-only snapshot addressed only by the drop-in's submission aliases."""

    MAX_ARTIFACT_BYTES = 32 * 1024 * 1024

    # docstr-coverage:excused `TODO(AE-392): document __init__.`
    def __init__(self, artifacts: Mapping[str, bytes]) -> None:  # noqa: DOC101, DOC103  # TODO(AE-392)
        super().__init__(Path("."))
        self.artifacts = MappingProxyType(dict(artifacts))

    @classmethod
    # docstr-coverage:excused `TODO(AE-392): document snapshot.`
    def snapshot(cls, workspace: Workspace, artifacts: Mapping[str, str]) -> ReviewWorkspace:
        contents = {}
        for alias, source in artifacts.items():
            descriptors = []
            try:
                descriptors.append(os.open(workspace.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW))
                parts = Path(source).parts
                if not parts or Path(source).is_absolute() or ".." in parts:
                    raise ValueError("invalid source")
                for part in parts[:-1]:
                    descriptors.append(
                        os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptors[-1])
                    )
                descriptors.append(
                    os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptors[-1])
                )
                if not stat.S_ISREG(os.fstat(descriptors[-1]).st_mode):
                    raise ValueError("not a regular file")
                with os.fdopen(os.dup(descriptors[-1]), "rb") as file:
                    content = file.read(cls.MAX_ARTIFACT_BYTES + 1)
                if len(content) > cls.MAX_ARTIFACT_BYTES:
                    raise ValueError("artifact too large")
                contents[alias] = content
            except (OSError, ValueError):
                raise ToolError(f"Submission artifact unavailable: {alias}") from None
            finally:
                for descriptor in reversed(descriptors):
                    os.close(descriptor)
        return cls(contents)

    # docstr-coverage:excused `TODO(AE-392): document resolve.`
    def resolve(self, rel: str) -> Path:
        raise ToolError("artifact unavailable")

    # docstr-coverage:excused `TODO(AE-392): document read_bytes.`
    def read_bytes(self, rel: str) -> bytes:
        if rel not in self.artifacts:
            raise ToolError("artifact unavailable")
        return self.artifacts[rel]

    # docstr-coverage:excused `TODO(AE-392): document read_file.`
    def read_file(self, rel: str) -> str:
        try:
            return self.read_bytes(rel).decode("utf-8")
        except UnicodeError:
            raise ToolError("artifact is not UTF-8 text; use read_pdf for a PDF") from None

    # docstr-coverage:excused `TODO(AE-392): document list_files.`
    def list_files(self, rel: str) -> str:
        if rel != ".":
            raise ToolError("artifact unavailable")
        return "\n".join(sorted(self.artifacts))

    # docstr-coverage:excused `TODO(AE-392): document write_file.`
    def write_file(self, rel: str, content: str) -> str:
        raise ToolError("review workspace is read-only")

    # docstr-coverage:excused `TODO(AE-392): document run_shell.`
    def run_shell(self, command: str, timeout_seconds: float) -> str:
        raise ToolError("review workspace is read-only")

    # docstr-coverage:excused `TODO(AE-392): document run_shell_async.`
    async def run_shell_async(self, command: str, timeout_seconds: float) -> str:
        raise ToolError("review workspace is read-only")

    # docstr-coverage:excused `TODO(AE-392): document run_background.`
    def run_background(self, command: str) -> str:
        raise ToolError("review workspace is read-only")


@dataclass
class RunContext:
    """Everything a tool, gate or coding agent may touch during a run."""

    workspace: Workspace
    state_dir: Path
    env: Mapping[str, str]
    usage: UsageLedger
    budget: Budget
    telemetry: Telemetry
    sleep: Sleep = asyncio.sleep
    resources: ResourceMonitor | None = None
    now: Clock = utc_now
    steering: Steering | None = None

    # docstr-coverage:excused `TODO(AE-392): document refresh_resources.`
    async def refresh_resources(self, *, force: bool = False) -> None:
        if self.resources is not None:
            await self.resources.refresh(self, force=force)

    # docstr-coverage:excused `TODO(AE-392): document model_usage.`
    def model_usage(self) -> dict[str, float | None]:
        snapshot = self.resources.snapshot(self.budget.model_resource) if self.resources else None
        metrics = snapshot.metrics if snapshot else {}
        cost, tokens = metrics.get("cost_usd"), metrics.get("total_tokens")
        return {
            "model_cost_usd": cost.value if cost and cost.unit == "USD" else None,
            "reported_tokens": tokens.value if tokens and tokens.unit == "tokens" else None,
        }

    # docstr-coverage:excused `TODO(AE-392): document budget_exhausted.`
    def budget_exhausted(self) -> bool:
        return self.budget.exhausted(self.usage, now=self.now(), **self.model_usage()) or bool(
            self.resources and self.resources.exhausted()
        )

    # docstr-coverage:excused `TODO(AE-392): document budget_status.`
    async def budget_status(self, *, force: bool = False) -> str:
        await self.refresh_resources(force=force)
        now = self.now()
        lines = [self.budget.describe(self.usage, now=now, **self.model_usage())]
        if self.resources:
            lines.append(self.resources.describe(now))
        else:
            lines.append("external resources: not configured")
        return "\n".join(lines)

    async def wait(self, seconds: float) -> float:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
        """Wait up to seconds, waking for pending operator steering. Return the time spent sleeping."""
        if self.steering is None:
            await self.sleep(seconds)
            return seconds
        waited = 0.0
        while waited < seconds:
            if self.steering.pending():
                break
            await self.steering.poll()
            if self.steering.pending():
                break
            chunk = min(seconds - waited, self.steering.options.poll_interval_seconds)
            await self.sleep(chunk)
            waited += chunk
        return waited

    @property
    def model(self) -> str:  # noqa: DOC501, DOC503  # TODO(AE-392)
        """The model every agent and coding agent uses. CRUX_MODEL is the only place it is set."""
        if not self.env.get("CRUX_MODEL"):
            raise InvalidDropInError("CRUX_MODEL is not set")
        return self.env["CRUX_MODEL"]

    @property
    def reasoning_effort(self) -> str | None:
        """The reasoning effort for every agent and coding agent, from CRUX_REASONING_EFFORT."""
        return self.env.get("CRUX_REASONING_EFFORT") or None
