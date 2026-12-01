"""OpenRouter experiments: explicit credentials and a shared, separate spending pool.

Run from the workspace: python -m crux_scaffold.experiment_api status|call.
Experiment tokens never enter the scaffold inference ledger or priced generations.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import io
import json
import math
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
import warnings
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image
from pydantic import Field

from crux_scaffold.errors import InvalidDropInError
from crux_scaffold.resources import (
    RESOURCE_PROVIDERS,
    ResourceMetric,
    ResourceOptions,
    ResourceProvider,
    ResourceReadError,
    ResourceSnapshot,
)

if TYPE_CHECKING:
    from crux_scaffold.workspace import RunContext

KEY = "OPENROUTER_EXPERIMENT_API_KEY"
BUDGET = "OPENROUTER_EXPERIMENT_BUDGET_USD"
STATE = "OPENROUTER_EXPERIMENT_STATE_DIR"
KEY_CAP = "OPENROUTER_EXPERIMENT_KEY_CAP_USD"
BILLING = "OPENROUTER_EXPERIMENT_BILLING_MODE"
BASE = "https://openrouter.ai/api/v1/"
MAX_REQUEST_BYTES = 20_000_000


class ExperimentError(ResourceReadError):
    """Fixed safe feedback; never embeds provider bodies, credentials or prompts."""


# docstr-coverage:excused `TODO(AE-392): document _NoRedirect.`
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # docstr-coverage:excused `TODO(AE-392): document redirect_request.`
    def redirect_request(self, *args):  # type: ignore[no-untyped-def]  # TODO(AE-393)
        return None


_HTTP = urllib.request.build_opener(_NoRedirect)


# docstr-coverage:excused `TODO(AE-392): document number.`
def number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ExperimentError("experiment usage measurement invalid; new experiments paused")
    return float(value)


# docstr-coverage:excused `TODO(AE-392): document validate.`
def validate(env: Mapping[str, str]) -> float:
    if any(not env.get(k, "").strip() for k in (KEY, BUDGET, "OPENROUTER_API_KEY", "RUN_SLUG")):
        raise InvalidDropInError(f"experiments require {KEY}, {BUDGET}, OPENROUTER_API_KEY and RUN_SLUG")
    if env[KEY] == env["OPENROUTER_API_KEY"]:
        raise InvalidDropInError("agent inference and experiment credentials must be distinct")
    if env.get(BILLING, "credits") not in {"credits", "byok"}:
        raise InvalidDropInError(f"{BILLING} must be credits or byok")
    try:
        allocation = number(float(env[BUDGET]))
        key_cap = number(float(env.get(KEY_CAP, env[BUDGET])))
        if allocation <= 0 or key_cap <= 0:
            raise ValueError
    except (ValueError, ExperimentError):
        raise InvalidDropInError(f"{BUDGET} must be a finite positive USD allocation") from None
    return allocation


@contextmanager
# docstr-coverage:excused `TODO(AE-392): document _database.`
def _database(env: Mapping[str, str], root: Path | None = None) -> Iterator[sqlite3.Connection]:
    directory = Path(env.get(STATE) or (root or Path.cwd()) / ".experiment-api")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / "receipts.sqlite3"
    with closing(sqlite3.connect(path, timeout=30)) as connection, connection:
        path.chmod(0o600)
        connection.execute(
            "CREATE TABLE IF NOT EXISTS identity (singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
            "run TEXT, fingerprint TEXT, allocation REAL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS receipts (generation_id TEXT PRIMARY KEY, cost REAL, payload TEXT)"
        )
        binding = env[KEY] + "\0" + env.get(BILLING, "credits")
        identity = (env["RUN_SLUG"], hashlib.sha256(binding.encode()).hexdigest(), float(env[BUDGET]))
        connection.execute("INSERT OR IGNORE INTO identity VALUES (1, ?, ?, ?)", identity)
        if connection.execute("SELECT run, fingerprint, allocation FROM identity").fetchone() != identity:
            raise ExperimentError("experiment identity changed; operator must reconcile the saved run before rebinding")
        yield connection


# docstr-coverage:excused `TODO(AE-392): document _request.`
def _request(env: Mapping[str, str], path: str, payload: dict | None = None, *, timeout: float = 10) -> dict:
    body = json.dumps(payload).encode() if payload else None
    if body is not None and len(body) > MAX_REQUEST_BYTES:
        raise ExperimentError("experiment request exceeds 20000000 bytes; reduce prompt or images")
    request = urllib.request.Request(
        BASE + path, data=body, headers={"Authorization": f"Bearer {env[KEY]}", "Content-Type": "application/json"}
    )
    for attempt in range(3 if payload else 1):
        try:
            with _HTTP.open(request, timeout=timeout) as response:
                raw = response.read(8_388_609)
            if len(raw) > 8_388_608:
                raise ValueError
            result = json.loads(raw)
            if not isinstance(result, dict) or "error" in result:
                raise ValueError
            return result
        except urllib.error.HTTPError as error:
            with error:
                try:
                    metadata = json.loads(error.read(65536)).get("error", {}).get("metadata", {})
                    if not isinstance(metadata, dict):
                        metadata = {}
                except (ValueError, AttributeError):
                    metadata = {}
            transient = error.code in {429, 500, 502, 503, 504} or (
                error.code == 402 and metadata.get("limit_source") == "openrouter_in_flight_budget"
            )
            try:
                delay = max(2**attempt, float(error.headers.get("Retry-After", "0")))
            except (ValueError, TypeError):
                delay = 2**attempt
            if transient and payload and attempt < 2 and math.isfinite(delay) and delay <= 30:
                time.sleep(delay)
                continue
            if transient:
                raise ExperimentError(
                    "experiment provider temporarily unavailable; retry later on the same key"
                ) from None
            raise ExperimentError(
                "experiment request rejected; check experiment key, credits and permissions; "
                "agent inference remains separate"
            ) from None
        except (OSError, ValueError):
            # A timeout can have been billed. Do not silently resubmit an ambiguous request.
            raise ExperimentError("experiment provider response unavailable; reconcile usage before retrying") from None
    raise AssertionError("unreachable")


# docstr-coverage:excused `TODO(AE-392): document status.`
def status(env: Mapping[str, str], *, root: Path | None = None) -> dict:
    allocation = validate(env)
    with _database(env, root) as database:
        database_usage = database.execute("SELECT COALESCE(SUM(cost), 0) FROM receipts").fetchone()[0]
    try:
        data = _request(env, "key")["data"]
        spent, cap, remaining = (number(data[k]) for k in ("usage", "limit", "limit_remaining"))
        if data.get("limit_reset") is not None or cap > float(env.get(KEY_CAP, allocation)) or cap <= 0:
            raise ExperimentError("experiment key needs a non-resetting provider cap at or below the declared key cap")
        byok = number(data["byok_usage"])
        mode = env.get(BILLING, "credits")
        if mode == "credits" and byok != 0:
            raise ExperimentError("experiment key has BYOK usage; reconcile billing route before new experiments")
        if mode == "byok" and data.get("include_byok_in_limit") is not True:
            raise ExperimentError("experiment provider key cap must include BYOK before new experiments")
        remaining_limits = [number(item["remaining_usd"]) for item in data.get("budgets", [])]
    except (KeyError, TypeError):
        raise ExperimentError("experiment usage response incomplete; new experiments paused") from None
    paced_spend = max(spent + byok, database_usage)
    return {
        "purpose": "experiments",
        "run_slug": env["RUN_SLUG"],
        "allocation_usd": allocation,
        "spent_usd": paced_spend,
        "provider_usage_usd": spent,
        "provider_limit_usd": cap,
        "billing_mode": mode,
        "provider_byok_usage_usd": byok,
        "remaining_usd": min(max(0, allocation - paced_spend), remaining, *remaining_limits),
        "receipt_cost_usd": database_usage,
        "unattributed_usd": max(0, spent + byok - database_usage),
        "account_balance_usd": None,
        "as_of": datetime.now(UTC).isoformat(),
        "note": "One shared experiment pool; lifetime key usage counts toward this run. "
        "Run allowance is cooperative; the provider cap is the billing backstop. "
        "Settlement may lag. BYOK meters upstream inference separately from OpenRouter charges; "
        "these are provider-reported amounts, not invoice reconciliation. "
        "Account funds and in-flight commitments are unknown.",
    }


# docstr-coverage:excused `TODO(AE-392): document record.`
def record(env: Mapping[str, str], receipt: dict) -> None:
    with _database(env) as database:
        database.execute(
            "INSERT OR IGNORE INTO receipts VALUES (?, ?, ?)",
            (receipt["generation_id"], number(receipt["cost_usd"]), json.dumps(receipt)),
        )


# docstr-coverage:excused `TODO(AE-392): document _content.`
def _content(prompt: str, image_files: Sequence[Path]) -> str | list[dict]:
    if not image_files:
        return prompt
    parts = [{"type": "text", "text": prompt}]
    remaining = MAX_REQUEST_BYTES
    for path in image_files:
        try:
            if not path.is_file():
                raise ValueError
            with path.open("rb") as stream:
                data = stream.read(remaining + 1)
            remaining -= len(data)
            if remaining < 0:
                raise ExperimentError("experiment images exceed request size; reduce images")
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as picture:
                    mime = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}.get(
                        picture.format  # type: ignore[arg-type]  # TODO(AE-394)
                    )
                    if mime is None:
                        raise ValueError
                    picture.verify()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise ExperimentError(
                "experiment image unavailable or invalid; use local PNG, JPEG, WebP or GIF files"
            ) from None
        parts.append(
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64," + base64.b64encode(data).decode("ascii")}}  # type: ignore[dict-item]  # TODO(AE-394)
        )
    return parts


# docstr-coverage:excused `TODO(AE-392): document complete.`
def complete(
    env: Mapping[str, str],
    model: str,
    prompt: str,
    *,
    provider: str,
    max_tokens: int,
    agent: str,
    experiment: str,
    image_files: Sequence[Path] = (),
) -> dict:
    if not 1 <= max_tokens <= 32768 or not prompt.strip():
        raise ExperimentError("experiment needs a nonempty prompt and max_tokens between 1 and 32768")
    if any(not re.fullmatch(r"[A-Za-z0-9_./:@-]{1,160}", v) for v in (model, provider, agent, experiment)):
        raise ExperimentError("experiment model, provider, agent and experiment identifiers are invalid")
    content = _content(prompt, image_files)
    current = status(env)
    if current["remaining_usd"] <= 0:
        raise ExperimentError("experiment credit exhausted; continue analysis and writing with agent inference")
    result = _request(
        env,
        "chat/completions",
        {
            "model": model,
            "messages": [{"role": "user", "content": content}],
            "max_tokens": max_tokens,
            "provider": {"only": [provider], "allow_fallbacks": False},
        },
        timeout=180,
    )
    identifier = result.get("id")
    usage = result.get("usage", {})
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", identifier):
        raise ExperimentError("experiment generation identity missing; reconcile provider usage")
    expected_byok = env.get(BILLING, "credits") == "byok"
    if not isinstance(usage, dict) or usage.get("is_byok") is not expected_byok or usage.get("cost") is None:
        raise ExperimentError("experiment usage receipt missing or unexpected billing mode; reconcile before retrying")
    openrouter_cost = number(usage["cost"])
    upstream_cost = number(usage.get("cost_details", {}).get("upstream_inference_cost")) if expected_byok else 0
    receipt = {
        "generation_id": identifier,
        "cost_usd": openrouter_cost + upstream_cost,
        "agent": agent,
        "openrouter_cost_usd": openrouter_cost,
        "upstream_cost_usd": upstream_cost,
        "billing_mode": env.get(BILLING, "credits"),
        "experiment": experiment,
        "run_slug": env["RUN_SLUG"],
        "model": model,
        "provider": provider,
        "input_tokens": usage.get("prompt_tokens"),
        "output_tokens": usage.get("completion_tokens"),
        "image_count": len(image_files),
        "purpose": "experiments",
        "as_of": datetime.now(UTC).isoformat(),
    }
    record(env, receipt)
    try:
        answer = result["choices"][0]["message"]["content"]
        if not isinstance(answer, str) or not answer:
            raise ValueError
    except (KeyError, IndexError, TypeError, ValueError):
        raise ExperimentError(
            "experiment returned no usable answer; billed usage retained, do not treat it as success"
        ) from None
    return {"answer": answer, "receipt": receipt}


# docstr-coverage:excused `TODO(AE-392): document ExperimentOptions.`
class ExperimentOptions(ResourceOptions):
    refresh_seconds: float = Field(30, ge=0, allow_inf_nan=False)


@RESOURCE_PROVIDERS.register
# docstr-coverage:excused `TODO(AE-392): document OpenRouterExperiments.`
class OpenRouterExperiments(ResourceProvider):
    type_name = "openrouter-experiments"
    Options = ExperimentOptions  # type: ignore[assignment]  # TODO(AE-394)

    # docstr-coverage:excused `TODO(AE-392): document validate.`
    def validate(self, env: Mapping[str, str]) -> None:
        validate(env)
        if self.options.limits:  # type: ignore[attr-defined]  # TODO(AE-394)
            raise InvalidDropInError("experiment limits stop submissions only; do not set whole-run resource limits")

    # docstr-coverage:excused `TODO(AE-392): document read.`
    async def read(self, ctx: RunContext) -> ResourceSnapshot:
        report = await asyncio.to_thread(status, ctx.env, root=ctx.workspace.root)
        return ResourceSnapshot(
            as_of=datetime.fromisoformat(report["as_of"]),
            metrics={
                key: ResourceMetric(value=report[key], unit="USD")
                for key in ("allocation_usd", "spent_usd", "remaining_usd", "receipt_cost_usd", "unattributed_usd")
            },
            note=f"Billing mode: {report['billing_mode']}. {report['note']}",
        )


# docstr-coverage:excused `TODO(AE-392): document main.`
def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="refresh shared experiment allowance; never prints credentials")
    call = commands.add_parser("call", help="one experimental model call using only the experiment credential")
    for name in ("model", "provider", "agent", "experiment"):
        call.add_argument("--" + name, required=True)
    call.add_argument("--prompt-file", type=Path, required=True)
    call.add_argument(
        "--image-file",
        type=Path,
        action="append",
        default=[],
        help="local PNG/JPEG/WebP/GIF input; repeat for multiple images in order",
    )
    call.add_argument("--max-tokens", type=int, required=True)
    args = parser.parse_args(argv)
    env = dict(os.environ) if env is None else env
    try:
        result = (
            status(env)
            if args.command == "status"
            else complete(
                env,
                args.model,
                args.prompt_file.read_text(),
                provider=args.provider,
                max_tokens=args.max_tokens,
                agent=args.agent,
                experiment=args.experiment,
                image_files=args.image_file,
            )
        )
    except (ExperimentError, InvalidDropInError) as error:
        print(str(error))
        return 2
    except (OSError, UnicodeError):
        print("experiment input or state unavailable; check private workspace paths")
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
