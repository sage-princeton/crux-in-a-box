"""Run the historical PDF-only TabPFN panel through OpenRouter, independently of research inference."""

import argparse
import asyncio
import fcntl
import hashlib
import json
import logging
import math
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from agents import OpenAIProvider, set_tracing_disabled
from budget import Budget, publish, publish_text
from openai import AsyncOpenAI
from prepare import HERE
from render import render
from tabpfn_extensions import history_table, paper_problem, reviewer_scores
from telemetry import Observation

from crux_scaffold.config import load_config
from crux_scaffold.context_strategies import CONTEXT_STRATEGIES
from crux_scaffold.drop_in import DropInDirectory
from crux_scaffold.errors import ToolError
from crux_scaffold.gates import judge_panel
from crux_scaffold.openai_agents_sdk.agent_inventory import AgentInventory
from crux_scaffold.openai_agents_sdk.coding_tasks import CodingTasks
from crux_scaffold.openai_agents_sdk.delegation_limiter import DelegationLimiter
from crux_scaffold.openai_agents_sdk.model_connection import ModelConnection
from crux_scaffold.openai_agents_sdk.openai_agents_runtime import OpenAIAgentsRuntime
from crux_scaffold.openai_agents_sdk.runtime_config import RuntimeConfig
from crux_scaffold.openai_agents_sdk.scaffold_connection_manager import ScaffoldConnectionManager
from crux_scaffold.openai_agents_sdk.sdk_tool_adapter import SdkToolAdapter
from crux_scaffold.openai_agents_sdk.verdict import Verdict
from crux_scaffold.telemetry import NullTelemetry
from crux_scaffold.tools import TOOLS
from crux_scaffold.usage import UsageLedger
from crux_scaffold.workspace import ReviewWorkspace, RunContext, Workspace

HISTORICAL = HERE.parents[1] / "scaffolds/sdk/run-harness/tabpfn-full"
LOG = logging.getLogger(__name__)


class Meter:
    """Record each paid Responses API call, including intermediate PDF-reading turns.

    :ivar budget: Study budget charged for completed reviewer calls.
    """

    def __init__(self, budget: Budget, run: str, key: str):
        """Bind provider usage to a particular blinded submission and budget.

        :param budget: Combined research and review budget.
        :param run: Stable study identifier.
        :param key: Blinded submission cache fingerprint.
        """
        self.budget, self.run, self.key = budget, run, key

    async def before(self, request: httpx.Request) -> None:  # noqa: DOC501, DOC503  # TODO(AE-383)
        """Enforce the shared study limits before sending an inference request.

        :param request: Outgoing reviewer HTTP request.
        """
        if self.budget.status()["phase"] in {"stopped", "accounting-hold"}:
            raise RuntimeError("Review budget exhausted or metering unavailable")

    async def after(self, response: httpx.Response) -> None:
        """Persist only model identity, timestamps, usage and OpenRouter's billed cost.

        :param response: Provider response including usage.
        """
        if response.status_code != 200 or response.request.url.path.rstrip("/").split("/")[-1] != "responses":
            return
        await response.aread()
        data = response.json()
        usage = data.get("usage") or {}
        cost = usage.get("cost")
        known = isinstance(cost, (int, float)) and math.isfinite(cost) and cost >= 0
        counts = {
            k: usage[src]
            for k, src in (("input", "input_tokens"), ("output", "output_tokens"))
            if type(usage.get(src)) is int
        }
        cached = (usage.get("input_tokens_details") or {}).get("cached_tokens", 0)
        if type(cached) is int and 0 < cached <= counts.get("input", 0):
            counts["input"] -= cached
            counts["input_cached_tokens"] = cached
        request = json.loads(response.request.content)
        self.budget.ledger.put(
            Observation.record(
                self.run,
                "review-" + self.key,
                data["id"],
                "Blind paper review",
                time.time(),
                request["model"],
                counts,
                {"provider": cost} if known else None,
                True,
            )
        )


class CachedJudges:
    """Retain completed independent reviews if a sibling fails or the service restarts.

    :ivar cache: Per-submission directory for completed votes.
    """

    def __init__(self, runtime: OpenAIAgentsRuntime, models: list[str], cache: Path):
        """Bind the immutable submission cache to the ordered historical model list.

        :param runtime: Historical SDK reviewer runtime.
        :param models: Ordered external panel model IDs.
        :param cache: Private per-submission cache directory.
        """
        self.runtime, self.models, self.cache = runtime, models, cache

    async def judge(self, *args, model: str, **kwargs) -> Verdict:  # type: ignore[no-untyped-def]  # noqa: DOC103  # TODO(AE-383, AE-384)
        """Invoke one independent reviewer once per complete result for this PDF and rubric.

        :param model: Provider model identifier.
        :param args: Positional arguments for the historical judge.
        :param kwargs: Remaining keyword arguments for the historical judge.
        :returns: The completed independent review.
        """
        path = self.cache / f"judge-{self.models.index(model)}.json"
        if path.is_file():
            return Verdict.model_validate_json(path.read_bytes())
        verdict = await self.runtime.judge(*args, model=model, **kwargs)
        publish(path, verdict.model_dump(), 0o600)
        return verdict


class BlindPanel:
    """Prepare only the anonymous PDF, then run and publish the historical majority vote.

    :ivar gate: Historical blind-review gate configuration.
    """

    def __init__(self, workspace: Path, state: Path, run: str):
        """Resolve the checked-in historical gate, rubric and model provider configuration.

        :param workspace: Research worktree shared by the CLI and its workers.
        :param state: Trusted study directory containing durable controller records.
        :param run: Stable study identifier.
        """
        self.workspace, self.state, self.run = Workspace(workspace), state, run
        self.drop = DropInDirectory(HISTORICAL, load_config(HISTORICAL))
        self.gate = self.drop.config.gates["research_review"]
        self.models = self.gate["models"]
        self.rubric = self.drop.read(self.gate["rubric"])
        self.public = self.state / "public"

    def key(self, digest: str) -> str:
        """Use the historical gate's content, rubric and ordered-panel fingerprint.

        :param digest: SHA-256 of the anonymous PDF bytes.
        :returns: Submission cache fingerprint.
        """
        return hashlib.sha256((digest + self.rubric + "".join("\n" + m for m in self.models)).encode()).hexdigest()

    async def evaluate(self, *, retry: bool = False) -> None:  # noqa: DOC501, DOC503  # TODO(AE-383)
        """Validate the submitted draft, meter the isolated panel, and publish a digest-bound verdict.

        :param retry: Allow an operator-inspected interrupted review to resume.
        """
        budget = Budget(self.state)
        limits = budget.status()
        if limits["phase"] in {"stopped", "accounting-hold"}:
            return
        final = limits["phase"] == "finalize" or (self.state / "finalizing").exists()
        try:
            snapshot = ReviewWorkspace.snapshot(self.workspace, {"request": "REVIEW_REQUEST.json"})
            request = json.loads(snapshot.read_file("request"))
        except (ValueError, ToolError):
            request = {}
        request = request if isinstance(request, dict) else {}
        requested = request.get("paper_sha256")
        if not final and not requested:
            return
        paper = ReviewWorkspace.snapshot(self.workspace, {"submission.pdf": "paper/paper.pdf"})
        digest = hashlib.sha256(paper.read_bytes("submission.pdf")).hexdigest()
        if not final and digest != requested:
            return
        key = self.key(digest)
        directory = self.state / "reviews" / key
        directory.mkdir(parents=True, exist_ok=True)
        report = directory / "panel.json"
        archive = f"reviews/{key}.json"
        if not report.exists():
            started = directory / "in-flight"
            partial = directory / "partial.json"
            if started.exists() and not retry and (not partial.exists() or time.time() - partial.stat().st_mtime < 60):
                return
            meta = ReviewWorkspace.snapshot(self.workspace, {p: p for p in ["paper/abstract.txt", "paper/paper.aux"]})
            if problem := paper_problem(meta, paper):
                publish(
                    self.public / "REVIEW_STATUS.json", {"complete": False, "paper_sha256": digest, "feedback": problem}
                )
                return
            publish(
                self.public / "REVIEW_STATUS.json",
                {
                    "complete": False,
                    "paper_sha256": digest,
                    "passed": False,
                    "pending": True,
                    "feedback": "Blind review pending. An interrupted panel can be resumed by the operator.",
                },
            )
            started.touch()
            try:
                verdict, members = await self.vote(paper, directory, key, budget)
            except Exception as exc:
                failure = {
                    "complete": False,
                    "passed": False,
                    "paper_sha256": digest,
                    "feedback": f"Panel interrupted ({type(exc).__name__}). Completed reviewers are cached.",
                }
                publish(partial, failure, 0o600)
                publish(self.public / "REVIEW_STATUS.json", failure)
                raise
            record = {
                "paper_sha256": digest,
                "complete": all(member["completed"] for member in members),
                "passed": verdict["passed"],
                "feedback": verdict["feedback"],
                "review_path": archive,
            }
            direction = request.get("direction") if requested == digest else None
            record.update(
                reviewed_at=time.time(),
                phase="final" if final else "research",
                direction=" ".join(direction.split())[:80]
                if isinstance(direction, str) and direction.strip()
                else "unlabeled",
            )
            publish(directory / "members.json", {"members": members}, 0o600)
            publish(report if record["complete"] else partial, record, 0o600)
        else:
            record = json.loads(report.read_text())
        (self.public / "reviews").mkdir(exist_ok=True, mode=0o755)
        archived = self.public / archive
        if not archived.is_file() or json.loads(archived.read_text()) != record:
            publish(archived, record)
        self.history()
        publish(self.public / "REVIEW_STATUS.json", record)

    def history(self) -> None:
        """Render every distinct archived review, including entries from an earlier installation.

        :returns: None after publishing the review table if it changed.
        """
        entries = []
        for path in (self.public / "reviews").glob("*.json"):
            record = json.loads(path.read_text())
            stamp = record.get("reviewed_at", path.stat().st_mtime)
            entries.append(
                (
                    stamp,
                    path.name,
                    {
                        **record,
                        "phase": record.get("phase", "unknown"),
                        "time": datetime.fromtimestamp(stamp, UTC).strftime("%m-%d %H:%M"),
                        "direction": record.get("direction", "unlabeled"),
                        "reviewers": reviewer_scores(record["feedback"]),
                    },
                )
            )
        table = history_table([row for _, _, row in sorted(entries)])
        path = self.public / "REVIEW_HISTORY.md"
        if not path.is_file() or path.read_text() != table:
            publish_text(path, table)

    async def vote(self, paper: ReviewWorkspace, cache: Path, key: str, budget: Budget) -> tuple[dict, list]:  # noqa: DOC501, DOC503  # TODO(AE-383)
        """Use the SDK's blind judge implementation, PDF tools, rubric and majority aggregation.

        :param paper: Read-only PDF snapshot exposed to the panel.
        :param cache: Private per-submission cache directory.
        :param key: Blinded submission cache fingerprint.
        :param budget: Combined research and review budget.
        :returns: Aggregate verdict and ordered individual votes.
        """
        provider = self.drop.config.runtime["model_provider"]
        if provider["base_url"] != "https://openrouter.ai/api/v1":
            raise ValueError("The historical reviewer provider has changed")
        env = {"CRUX_REASONING_EFFORT": "high", "CRUX_MODEL": self.models[0]}
        ctx = RunContext(paper, self.state, env, UsageLedger(), self.drop.config.budget, NullTelemetry())
        tools = {name: TOOLS.create(name, {}) for name in self.gate["tools"]}
        config = RuntimeConfig.from_config({"model_provider": provider})
        capacity = DelegationLimiter(self.drop.config.delegation.max_concurrent)
        tasks = CodingTasks(ctx, capacity, starts_in_background=False, wait_seconds=None)
        tool_adapter = SdkToolAdapter(tools, {}, tasks, capacity)
        strategy = CONTEXT_STRATEGIES.create("context", {"type": "persistent"})
        meter = Meter(budget, self.run, key)
        set_tracing_disabled(True)
        async with (
            httpx.AsyncClient(timeout=180, event_hooks={"request": [meter.before], "response": [meter.after]}) as http,
            AsyncOpenAI(
                api_key=os.environ["OPENROUTER_API_KEY"],
                base_url=provider["base_url"],
                http_client=http,  # type: ignore[arg-type]  # TODO(AE-385)
                max_retries=0,
            ) as client,
        ):
            upstream = OpenAIProvider(openai_client=client, use_responses=True)
            connection = ModelConnection(
                config.model_provider, env, {name: upstream.get_model(name) for name in self.models}
            )
            inventory = AgentInventory(
                ScaffoldConnectionManager(self.drop, ctx, connection), tool_adapter, lambda _: self.rubric
            )
            runtime = OpenAIAgentsRuntime(inventory, strategy, tasks, capacity, config, lambda _: "")
            judges = CachedJudges(runtime, self.models, cache)
            return await judge_panel(
                judges,  # type: ignore[arg-type]  # TODO(AE-385)
                "paper",
                self.rubric,
                render("submission.md"),
                self.models,
                tools=self.gate["tools"],
                max_turns=None,
                review_workspace=paper,
            )

    async def serve(self, once: bool, retry: bool) -> None:  # noqa: DOC501, DOC503  # TODO(AE-383)
        """Watch for review requests under a single trusted worker lock.

        :param once: Exit after processing the current request.
        :param retry: Allow an operator-inspected interrupted review to resume.
        """
        with (self.state / "review.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            while True:
                try:
                    await self.evaluate(retry=retry)
                except (OSError, ToolError, ValueError, TypeError, KeyError) as exc:
                    if once:
                        raise
                    LOG.debug("Submission unavailable (%s)", type(exc).__name__)
                except Exception as exc:
                    if once:
                        raise
                    LOG.error("Panel interrupted (%s). Inspect and retry the outstanding review.", type(exc).__name__)
                if once:
                    return
                retry = False
                await asyncio.sleep(10)


def main() -> None:
    """Start the external reviewer service or retry an operator-inspected incomplete panel.

    :returns: None after the selected command completes.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--retry", action="store_true")
    args = parser.parse_args()
    asyncio.run(BlindPanel(args.workspace, args.state, args.run).serve(args.once, args.retry))


if __name__ == "__main__":
    main()
