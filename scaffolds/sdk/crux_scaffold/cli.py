from __future__ import annotations  # noqa: D100  # TODO(AE-392)

import argparse
import asyncio
import errno
import os
import signal
import sys
import tempfile
from collections.abc import Coroutine, Mapping, Sequence
from pathlib import Path
from typing import Any

from crux_scaffold.coding_agents import CODING_AGENTS
from crux_scaffold.config import load_config
from crux_scaffold.drop_in import DropInDirectory
from crux_scaffold.errors import ContextLimitExceededError, InvalidDropInError, ModelRequestError
from crux_scaffold.openai_agents_sdk.model_provider import ModelProvider
from crux_scaffold.openai_agents_sdk.openai_agents_runtime import probe_model
from crux_scaffold.openai_agents_sdk.runtime_config import RuntimeConfig
from crux_scaffold.scaffold import Scaffold
from crux_scaffold.telemetry import LangfuseTelemetry, RunIdentity, Telemetry, telemetry_from_env
from crux_scaffold.usage import Budget, UsageLedger
from crux_scaffold.workspace import RunContext, Sleep, Workspace

PROBE_MARKER = "SCAFFOLD-PROBE"
PROBE_INSTRUCTIONS = "Reply with exactly the text you are asked for."
EXIT_OK, EXIT_PROBE_FAILED, EXIT_CONFIG, EXIT_STOPPED = 0, 1, 2, 3
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)


# docstr-coverage:excused `TODO(AE-392): document Stopped.`
class Stopped(Exception):
    # docstr-coverage:excused `TODO(AE-392): document __init__.`
    def __init__(self, signum: int) -> None:
        super().__init__(signal.Signals(signum).name)
        self.signum = signum


# docstr-coverage:excused `TODO(AE-392): document main.`
def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    *,
    telemetry: Telemetry | None = None,
    sleep: Sleep = asyncio.sleep,
    runtime_overrides: Mapping[str, Any] | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m crux_scaffold", description="Run a CRUX drop-in directory on an agent SDK."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("check", "validate a drop-in directory and print its assembly; no model calls"),
        ("run", "run the drop-in's loop, resuming from its state directory"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--drop-in", type=Path, required=True)
        command.add_argument(
            "--state-dir",
            type=Path,
            required=True,
            help="where the run's state is kept; a rerun with the same directory resumes the run",
        )
    probe = commands.add_parser("probe", help="one traced model call, and optionally one coding-agent turn")
    probe.add_argument("--drop-in", type=Path, help="use this drop-in's runtime and model-provider settings")
    probe.add_argument("--coding-agent", help="coding agent type to probe too, e.g. codex")
    args = parser.parse_args(argv)
    env = dict(os.environ) if env is None else env
    telemetry = telemetry or telemetry_from_env(env, RunIdentity.from_env(env))
    try:
        if args.command == "probe":
            runtime_config, judges = RuntimeConfig(), []
            if args.drop_in:
                # Provisioning precedes operator preparation. A model-only probe
                # needs provider settings, not resolved prompts or Slack steering.
                drop_in = DropInDirectory(args.drop_in.resolve(), load_config(args.drop_in))
                drop_in.import_extensions()
                spec = {key: value for key, value in drop_in.config.runtime.items() if key != "steering"}
                runtime_config = RuntimeConfig.from_config(spec)
                # Judge panel models run through the same provider: probe each so a wrong name fails before launch.
                judges = sorted({model for gate in drop_in.config.gates.values() for model in gate.get("models", [])})
            return asyncio.run(
                run_probe(
                    args.coding_agent, env, telemetry, model_provider=runtime_config.model_provider, judges=judges
                )
            )
        drop_in = DropInDirectory.load(args.drop_in)
        scaffold = Scaffold(
            drop_in,
            env,
            state_dir=args.state_dir,
            telemetry=telemetry,
            sleep=sleep,
            runtime_overrides=runtime_overrides,
        )
        if args.command == "check":
            print("\n".join(scaffold.describe()))
            return EXIT_OK
        if not isinstance(telemetry, LangfuseTelemetry):
            print("tracing off: LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are not set", file=sys.stderr)
        outcome = asyncio.run(until_stopped(scaffold.run()))
    except ContextLimitExceededError as exc:
        print(f"context limit: {exc}; state preserved; repair input/configuration before restarting", file=sys.stderr)
        return EXIT_CONFIG
    except ModelRequestError:
        # Provider bodies may echo credentials or prompts; report only the failure class.
        print(
            "model request rejected (HTTP 400); state preserved; repair input/configuration before restarting",
            file=sys.stderr,
        )
        return EXIT_CONFIG
    except InvalidDropInError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except Stopped as stop:
        print(f"stopped by {stop}; the unfinished iteration reruns when the scaffold restarts", file=sys.stderr)
        return 128 + stop.signum
    print(f"loop {outcome.status} in phase {outcome.phase}\n{outcome.final_output}")
    return EXIT_OK if outcome.status == "completed" else EXIT_STOPPED


async def until_stopped[T](coro: Coroutine[Any, Any, T]) -> T:  # noqa: DOC101, DOC103, DOC201, DOC501, DOC503  # TODO(AE-392)
    """Turn SIGTERM and SIGINT into cancellation, so open observations end, marked as stopped, and are flushed."""
    task = asyncio.ensure_future(coro)
    loop = asyncio.get_running_loop()
    received: list[int] = []

    # docstr-coverage:excused `TODO(AE-392): document stop.`
    def stop(signum: int) -> None:
        received.append(signum)
        task.cancel()

    for signum in STOP_SIGNALS:
        loop.add_signal_handler(signum, stop, signum)
    try:
        return await task
    except asyncio.CancelledError:
        if received:
            raise Stopped(received[0]) from None
        raise
    finally:
        for signum in STOP_SIGNALS:
            loop.remove_signal_handler(signum)


async def run_probe(  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
    coding_agent: str | None,
    env: Mapping[str, str],
    telemetry: Telemetry,
    *,
    model_provider: ModelProvider,
    judges: Sequence[str] = (),
) -> int:
    """The first two of the team's testing protocols: the agent can do anything at all, and tracing works."""
    if not isinstance(telemetry, LangfuseTelemetry):
        print("probe failed: LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY must be set", file=sys.stderr)
        return EXIT_PROBE_FAILED
    try:
        authorized = telemetry.client.auth_check()
    except Exception as exc:  # noqa: BLE001 - Provider failures must use the probe exit code and omit credentials.
        print(f"probe failed: could not reach Langfuse ({type(exc).__name__})", file=sys.stderr)
        return EXIT_PROBE_FAILED
    if not authorized:
        print("probe failed: Langfuse rejected the configured keys", file=sys.stderr)
        return EXIT_PROBE_FAILED
    request = f"Say exactly: {PROBE_MARKER}"
    try:
        with telemetry.trace("crux-probe"):
            replies = {"openai-agents": await probe_model(env, request, telemetry, model_provider=model_provider)}
            for model in judges:
                try:
                    reply = await probe_model(
                        {**env, "CRUX_MODEL": model}, request, telemetry, model_provider=model_provider
                    )
                except Exception as exc:  # noqa: BLE001 - A judge model's failure is a failed probe, without details.
                    reply = f"error: {type(exc).__name__}"
                replies[f"judge {model}"] = reply
            if coding_agent:
                replies[coding_agent] = await probe_coding_agent(coding_agent, env, telemetry, request)
    finally:
        telemetry.flush()
    failed = [name for name, reply in replies.items() if PROBE_MARKER not in reply]
    if failed:
        print(f"probe failed: {', '.join(failed)} did not answer {PROBE_MARKER}", file=sys.stderr)
        return EXIT_PROBE_FAILED
    print(f"{PROBE_MARKER} ok: {', '.join(replies)}; traced to Langfuse environment={telemetry.identity.environment}")
    return EXIT_OK


# docstr-coverage:excused `TODO(AE-392): document probe_coding_agent.`
async def probe_coding_agent(type_name: str, env: Mapping[str, str], telemetry: Telemetry, request: str) -> str:
    # The probe has no drop-in to read a prompt file from: it names one for the options and passes the text itself.
    cls, options = CODING_AGENTS.resolve(
        "probe", {"type": type_name, "description": "provisioning probe", "system_prompt": "probe"}
    )
    agent = cls("probe", options, system_prompt=PROBE_INSTRUCTIONS)  # type: ignore[arg-type]  # TODO(AE-394)
    directory = tempfile.TemporaryDirectory()
    try:
        root = Path(directory.name)
        ctx = RunContext(Workspace(root), root / ".state", env, UsageLedger(), Budget(), telemetry)  # type: ignore[call-arg]  # TODO(AE-394)
        return (await agent.run(request, ctx)).final_response
    finally:
        for attempt in range(6):
            try:
                directory.cleanup()
                break
            except OSError as exc:
                if exc.errno != errno.ENOTEMPTY or attempt == 5:
                    raise
                await asyncio.sleep(0.1 * 2**attempt)
