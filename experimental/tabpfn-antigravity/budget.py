"""Supervise the full-run resource envelope and publish status for native before-invocation hooks."""

import argparse
import json
import math
import os
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from render import render
from telemetry import Ledger


def add_start_limits(parser: argparse.ArgumentParser) -> None:
    """Register optional overrides shared by the host and budget start commands.

    :param parser: Parser for the applicable start subcommand.
    """
    parser.add_argument("--seconds", type=int, help="Wall-clock limit for a fresh study")
    parser.add_argument("--usd", type=float, help="Combined research and review inference budget in USD")
    parser.add_argument("--runpod-usd", type=float, help="Separate RunPod budget in USD")


def publish_text(path: Path, text: str, mode: int = 0o644) -> None:  # noqa: DOC104, DOC105  # TODO(AE-383)
    """Atomically replace a text document under a service-owned directory.

    :param path: Destination with an existing trusted parent directory.
    :param mode: Permissions for readers of the completed document.
    :param text: UTF-8 document contents.
    """
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as staging:
        try:
            staging.write(text)
            staging.flush()
            os.fchmod(staging.fileno(), mode)
            os.replace(staging.name, path)
        finally:
            Path(staging.name).unlink(missing_ok=True)


def publish(path: Path, value: dict, mode: int = 0o644) -> None:
    """Atomically publish a JSON document for a trusted service or the researcher.

    :param path: Filesystem destination.
    :param value: JSON-serializable document.
    :param mode: Unix permission bits.
    """
    publish_text(path, json.dumps(value) + "\n", mode)


class Budget:
    """Account for the single experiment's elapsed wall time and aggregate model spend.

    :ivar ceiling: Combined model spending limit in USD.
    """

    def __init__(self, state: Path):
        """Load the immutable study clock and the local metering database.

        :param state: Trusted study directory containing durable controller records.
        """
        self.state = state
        config = json.loads((state / "budget.json").read_text())
        self.start_time = config["started_at"]
        self.seconds = config["wall_seconds"]
        self.ceiling = config["limit_usd"]
        self.runpod_ceiling = config.get("runpod_limit_usd", 1000)  # Historical runs predate the persisted GPU limit.
        self.ledger = Ledger(state / "traces.db")

    @classmethod
    def start(  # type: ignore[no-untyped-def]  # TODO(AE-384)
        cls,
        state: Path,
        seconds: int | None = None,
        limit: float | None = None,
        *,
        runpod_limit: float | None = None,
        now: float | None = None,
    ):
        """Create the study envelope or resume the one already committed to disk.

        :param state: Trusted service-owned run directory.
        :param seconds: Optional wall time in seconds, including finalization.
        :param limit: Optional combined research and independent review ceiling in USD.
        :param runpod_limit: Optional separate RunPod ceiling in USD.
        :param now: Override for the initial UTC epoch time in tests.
        :returns: Budget opened against the immutable study clock.
        :raises ValueError: An explicit limit is invalid or conflicts with a saved limit.
        """
        overrides = {"wall_seconds": seconds, "limit_usd": limit, "runpod_limit_usd": runpod_limit}
        explicit = {name: value for name, value in overrides.items() if value is not None}
        if any(not math.isfinite(value) or value <= 0 for value in explicit.values()):
            raise ValueError("Budget limits must be positive and finite")
        state.mkdir(parents=True, exist_ok=True)
        path = state / "budget.json"
        config = {
            "started_at": time.time() if now is None else now,
            "wall_seconds": 5 * 24 * 60 * 60,
            "limit_usd": 25_000,
            "runpod_limit_usd": 1_500,
            **explicit,
        }
        with tempfile.NamedTemporaryFile(dir=state, mode="w") as fresh:
            json.dump(config, fresh)
            fresh.flush()
            os.fsync(fresh.fileno())
            try:
                os.link(fresh.name, path)
            except FileExistsError:
                pass
        budget = cls(state)
        actual = {
            "wall_seconds": budget.seconds,
            "limit_usd": budget.ceiling,
            "runpod_limit_usd": budget.runpod_ceiling,
        }
        if any(actual[name] != value for name, value in explicit.items()):
            raise ValueError("Existing run has different limits")
        return budget

    def phase(self, elapsed: float, spend: float, unpriced: int, runpod_spend: float | None = None) -> str:  # noqa: DOC104, DOC105  # TODO(AE-383)
        """Select the operating phase from time and cost across all conversations.

        :param elapsed: Elapsed study seconds.
        :param spend: Metered model charges in USD.
        :param runpod_spend: Most recent known run-owned pod bill, when available.
        :param unpriced: Count of generations awaiting trustworthy pricing.
        :returns: Current operating phase.
        """
        if elapsed >= self.seconds or spend >= self.ceiling or (runpod_spend or 0) >= self.runpod_ceiling:
            return "stopped"
        if unpriced:
            return "accounting-hold"
        if (
            elapsed >= 0.9 * self.seconds
            or spend >= 0.9 * self.ceiling
            or (runpod_spend or 0) >= 0.9 * self.runpod_ceiling
        ):
            return "finalize"
        return "research"

    def status(self, *, now: float | None = None) -> dict:
        """Return the independent wall clock, measured cost and the active phase.

        :param now: Override for the current UTC epoch time in tests.
        :returns: Time and cost snapshot for the loop and hook.
        """
        now = time.time() if now is None else now
        spend, unpriced = self.ledger.total(), self.ledger.unpriced()
        elapsed = max(0, now - self.start_time)
        try:
            gpu = json.loads((self.state / "runpod.json").read_text())
        except FileNotFoundError:
            gpu = {"status": "initializing"}
        if gpu["status"] != "disabled" and now - gpu.get("checked_at", now) > 75:
            gpu["status"] = "stale"
        phase = self.phase(elapsed, spend, self.ledger.overdue(now), gpu.get("billed_usd"))
        return {
            "phase": phase,
            "runpod": gpu,
            "runpod_limit_usd": self.runpod_ceiling,
            "as_of": now,
            "started_at": self.start_time,
            "deadline": self.start_time + self.seconds,
            "remaining_seconds": max(0, self.seconds - elapsed),
            "limit_usd": self.ceiling,
            "metered_usd": spend,
            "unpriced_generations": unpriced,
        }

    def watch(self, public: Path, units: list[str]) -> None:
        """Keep hook status fresh and stop the research and reviewer cgroups at exhaustion.

        :param public: Operator-owned status file readable by the study account.
        :param units: Study-owned systemd units to stop at a hard boundary.
        """
        while True:
            snapshot = self.status()
            publish(public, snapshot)
            finished = (public.parent / "RUN_OUTCOME.json").is_file()
            if not finished and snapshot["phase"] == "stopped":
                publish(self.state / "stop.json", snapshot, 0o600)
            if finished or snapshot["phase"] == "stopped":
                subprocess.run(["systemctl", "stop", *units], check=True)
                (self.state / "runpod-cleanup-ready").touch()
                return
            time.sleep(min(2, snapshot["remaining_seconds"]))


def runpod_note(snapshot: dict) -> str:
    """Render lag-aware RunPod billing separately from the inference allowance.

    :param snapshot: Trusted budget snapshot with the most recent provider measurement.
    :returns: Resource context for both fresh and in-flight conversations.
    """
    gpu = snapshot["runpod"]
    if gpu["status"] == "disabled" and gpu.get("billed_usd") is None:
        return render("runpod-disabled.md")
    billed = gpu.get("billed_usd")
    measured = gpu.get("billed_at")
    amount = (
        "unknown"
        if billed is None
        else f"${billed:.4f} (checked {datetime.fromtimestamp(measured, UTC):%H:%M UTC %Y-%m-%d})"
    )
    rate, pods = gpu.get("hourly_usd"), gpu.get("running_pods")
    return render(
        "runpod-budget.md",
        status=gpu["status"],
        billed=amount,
        ceiling=f"{snapshot['runpod_limit_usd']:.2f}",
        rate="unknown" if rate is None else f"${rate:.4f}/hour",
        pods="unknown" if pods is None else pods,
    )


def hook_response(snapshot: dict) -> dict:
    """Convert a trusted budget snapshot into a native PreInvocation result.

    :param snapshot: Published budget status as seen by the research account.
    :returns: Native PreInvocation termination or injection payload.
    """
    phase = snapshot["phase"]
    if phase in {"stopped", "accounting-hold"}:
        return {
            "terminationBehavior": "terminate",
            "injectSteps": [{"ephemeralMessage": render("budget-hold.md", phase=phase)}],
        }
    note = render(
        "budget-note.md",
        phase=phase,
        **{
            "remaining-seconds": round(snapshot["remaining_seconds"]),
            "spent-usd": f"{snapshot['metered_usd']:.4f}",
            "limit-usd": f"{snapshot['limit_usd']:.2f}",
        },
    )
    note += " " + runpod_note(snapshot)
    if phase == "finalize":
        note += " " + render("budget-final.md")
    return {"injectSteps": [{"ephemeralMessage": note}]}


def main() -> None:
    """Start the immutable clock, supervise a run, or serve an unprivileged CLI hook.

    :returns: None after the selected command completes.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    start = actions.add_parser("start")
    start.add_argument("state", type=Path)
    add_start_limits(start)
    watch = actions.add_parser("watch")
    watch.add_argument("state", type=Path)
    watch.add_argument("public", type=Path)
    watch.add_argument("units", nargs="+")
    hook = actions.add_parser("hook")
    hook.add_argument("public", type=Path)
    args = parser.parse_args()
    if args.action == "start":
        print(Budget.start(args.state, args.seconds, args.usd, runpod_limit=args.runpod_usd).start_time)
    elif args.action == "watch":
        Budget(args.state).watch(args.public, args.units)
    else:
        try:
            snapshot = json.loads(args.public.read_text())
            if time.time() - snapshot["as_of"] > 15 or time.time() >= snapshot["deadline"]:
                snapshot = {"phase": "stopped"}
            result = hook_response(snapshot)
        except (OSError, ValueError, TypeError, KeyError):
            result = hook_response({"phase": "accounting-hold"})
        print(json.dumps(result))


if __name__ == "__main__":
    main()
