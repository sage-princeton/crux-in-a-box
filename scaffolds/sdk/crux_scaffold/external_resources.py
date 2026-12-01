"""Run-scoped compute measurements from AWS Cost Explorer and Runpod REST API v2.

Contracts: docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_GetCostAndUsage.html
and docs.runpod.io/api-reference-v2/billing/get-pod-billing-history.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from pydantic import AwareDatetime, Field

from crux_scaffold.components import Options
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

MAX_BYTES = 1_048_576
MAX_PAGES = 100


# docstr-coverage:excused `TODO(AE-392): document _number.`
def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise TypeError("invalid resource measurement")
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError("invalid resource measurement")
    return number


# docstr-coverage:excused `TODO(AE-392): document _remaining.`
def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError("resource collection timed out")
    return remaining


# docstr-coverage:excused `TODO(AE-392): document _require.`
def _require(env: Mapping[str, str], *names: str) -> None:
    missing = [name for name in names if not env.get(name, "").strip()]
    if missing:
        raise InvalidDropInError("resource needs environment variable(s): " + ", ".join(missing))


# docstr-coverage:excused `TODO(AE-392): document _window.`
def _window(ctx: RunContext) -> tuple[datetime, datetime]:
    if ctx.usage.started_at is None:
        raise ValueError("run start is not recorded")
    start, end = ctx.usage.started_at, ctx.now()
    if start.utcoffset() is None or end.utcoffset() is None or end < start:
        raise ValueError("invalid resource time window")
    return start.astimezone(UTC), end.astimezone(UTC)


# docstr-coverage:excused `TODO(AE-392): document AwsComputeOptions.`
class AwsComputeOptions(ResourceOptions):
    profile_env: str = Field("AWS_PROFILE", min_length=1)
    region: str = Field("us-east-1", pattern=r"^[a-z]{2}(?:-[a-z]+)+-\d+$")
    tag_key: str = Field("Name", min_length=1, max_length=128)
    tag_value_env: str = Field("RUN_SLUG", min_length=1)
    refresh_seconds: float = Field(3600, ge=0, allow_inf_nan=False)
    timeout_seconds: float = Field(30, gt=0, allow_inf_nan=False)


@RESOURCE_PROVIDERS.register
# docstr-coverage:excused `TODO(AE-392): document AwsCompute.`
class AwsCompute(ResourceProvider):
    type_name = "aws-compute"
    Options = AwsComputeOptions  # type: ignore[assignment]  # TODO(AE-394)

    # docstr-coverage:excused `TODO(AE-392): document validate.`
    def validate(self, env: Mapping[str, str]) -> None:
        _require(env, self.options.profile_env, self.options.tag_value_env)  # type: ignore[attr-defined]  # TODO(AE-394)
        if not shutil.which("aws", path=env.get("PATH", os.defpath)):
            raise InvalidDropInError("aws-compute requires the AWS CLI in PATH")

    # docstr-coverage:excused `TODO(AE-392): document read.`
    async def read(self, ctx: RunContext) -> ResourceSnapshot:
        return await asyncio.to_thread(self._read, ctx)

    # docstr-coverage:excused `TODO(AE-392): document _aws.`
    def _aws(self, ctx: RunContext, deadline: float, service: str, action: str, body: dict | None = None) -> dict:
        region = "us-east-1" if service == "ce" else self.options.region  # type: ignore[attr-defined]  # TODO(AE-394)
        command = [
            "aws",
            "--profile",
            ctx.env[self.options.profile_env],  # type: ignore[attr-defined]  # TODO(AE-394)
            "--region",
            region,
            "--output",
            "json",
            "--no-cli-pager",
            "--no-paginate",
            service,
            action,
        ]
        if body is not None:
            command += ["--cli-input-json", json.dumps(body)]
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, env=dict(ctx.env), timeout=_remaining(deadline), check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError("AWS resource request unavailable") from None
        if result.returncode or len(result.stdout) > MAX_BYTES:
            raise ValueError("AWS resource request unavailable")
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict):
            raise TypeError("invalid AWS resource response")
        return payload

    # docstr-coverage:excused `TODO(AE-392): document _read.`
    def _read(self, ctx: RunContext) -> ResourceSnapshot:
        started, now = _window(ctx)
        deadline = time.monotonic() + self.options.timeout_seconds  # type: ignore[attr-defined]  # TODO(AE-394)
        try:
            account = self._aws(ctx, deadline, "sts", "get-caller-identity")["Account"]
            if not isinstance(account, str) or not re.fullmatch(r"\d{12}", account):
                raise ValueError("invalid AWS identity")
        except (ValueError, KeyError):
            raise ResourceReadError(
                "AWS profile authentication failed; run aws configure sso --use-device-code "
                "and retry with the configured profile"
            ) from None
        period = {"Start": started.date().isoformat(), "End": (now.date() + timedelta(days=1)).isoformat()}
        tag = ctx.env[self.options.tag_value_env]  # type: ignore[attr-defined]  # TODO(AE-394)
        query = {
            "TimePeriod": period,
            "Granularity": "DAILY",
            "Metrics": ["UnblendedCost", "UsageQuantity"],
            "GroupBy": [{"Type": "TAG", "Key": self.options.tag_key}, {"Type": "DIMENSION", "Key": "USAGE_TYPE"}],  # type: ignore[attr-defined]  # TODO(AE-394)
            "Filter": {
                "And": [
                    {
                        "Tags": {
                            "Key": self.options.tag_key,  # type: ignore[attr-defined]  # TODO(AE-394)
                            "Values": [tag],
                            "MatchOptions": ["EQUALS", "CASE_SENSITIVE"],
                        }
                    },
                    {"Dimensions": {"Key": "LINKED_ACCOUNT", "Values": [account]}},
                    {"Dimensions": {"Key": "SERVICE", "Values": ["Amazon Elastic Compute Cloud - Compute"]}},
                    {"Dimensions": {"Key": "REGION", "Values": [self.options.region]}},  # type: ignore[attr-defined]  # TODO(AE-394)
                ]
            },
        }
        metrics, cursors, rows = {}, set(), set()  # type: ignore[var-annotated]  # TODO(AE-394)
        total = 0.0
        for _ in range(MAX_PAGES):
            page = self._aws(ctx, deadline, "ce", "get-cost-and-usage", query)
            cursor = page.get("NextPageToken")
            if cursor and (not isinstance(cursor, str) or cursor in cursors):
                raise ValueError("AWS billing pagination did not advance")
            for bucket in page["ResultsByTime"]:
                interval = bucket["TimePeriod"]
                if not period["Start"] <= interval["Start"] < interval["End"] <= period["End"]:
                    raise ValueError("AWS returned an unexpected billing period")
                for group in bucket["Groups"]:
                    tag_group, usage_type = group["Keys"]
                    if tag_group != f"{self.options.tag_key}${tag}":  # type: ignore[attr-defined]  # TODO(AE-394)
                        raise ValueError("AWS returned another run's billing")
                    row = (interval["Start"], interval["End"], usage_type)
                    if row in rows:
                        raise ValueError("AWS billing pagination duplicated a row")
                    rows.add(row)
                    cost, usage = group["Metrics"]["UnblendedCost"], group["Metrics"]["UsageQuantity"]
                    if cost["Unit"] != "USD":
                        raise ValueError("AWS costs are not in USD")
                    total += _number(cost["Amount"])
                    key = "usage_" + usage_type
                    previous = metrics.get(key)
                    if previous and previous.unit != usage["Unit"]:
                        raise ValueError("AWS usage units changed")
                    amount = _number(usage["Amount"]) + (previous.value if previous else 0)
                    metrics[key] = ResourceMetric(value=amount, unit=usage["Unit"])
            if not cursor:
                break
            cursors.add(cursor)
            query["NextPageToken"] = cursor
        else:
            raise ValueError("AWS billing pagination limit reached")
        note = (
            f"Daily billing window {period['Start']} to {period['End']} UTC (end exclusive); "
            "UnblendedCost can lag more than 24 hours. The run's cost-allocation tag must be active. "
            "Day buckets may include time before the run started; use resources dedicated to this run."
        )
        if rows:
            metrics["cost_usd"] = ResourceMetric(value=total, unit="USD")
        else:
            note += " Billing pending: no attributed billing rows; cost is unknown."
        try:
            metrics["running_instances"] = ResourceMetric(value=self._running(ctx, deadline, tag), unit="instances")
        except (ValueError, KeyError, TypeError):
            note += " Live data: live instance count unavailable; current instance usage is unknown."
        return ResourceSnapshot(as_of=now, metrics=metrics, note=note)

    # docstr-coverage:excused `TODO(AE-392): document _running.`
    def _running(self, ctx: RunContext, deadline: float, tag: str) -> int:
        query = {
            "Filters": [
                {"Name": "tag:" + self.options.tag_key, "Values": [tag]},  # type: ignore[attr-defined]  # TODO(AE-394)
                {"Name": "instance-state-name", "Values": ["running"]},
            ]
        }
        instances, cursors = set(), set()
        for _ in range(MAX_PAGES):
            page = self._aws(ctx, deadline, "ec2", "describe-instances", query)
            for reservation in page["Reservations"]:
                for instance in reservation["Instances"]:
                    tags = {entry["Key"]: entry["Value"] for entry in instance.get("Tags", [])}
                    if tags.get(self.options.tag_key) != tag or instance["State"]["Name"] != "running":  # type: ignore[attr-defined]  # TODO(AE-394)
                        raise ValueError("unexpected AWS instance scope")
                    instances.add(instance["InstanceId"])
            cursor = page.get("NextToken")
            if not cursor:
                return len(instances)
            if not isinstance(cursor, str) or cursor in cursors:
                raise ValueError("AWS instance pagination did not advance")
            cursors.add(cursor)
            query["NextToken"] = cursor  # type: ignore[assignment]  # TODO(AE-394)
        raise ValueError("AWS instance pagination limit reached")


# docstr-coverage:excused `TODO(AE-392): document RunpodOptions.`
class RunpodOptions(ResourceOptions):
    api_key_env: str = Field("RUNPOD_API_KEY", min_length=1)
    run_slug_env: str = Field("RUN_SLUG", min_length=1)
    refresh_seconds: float = Field(60, ge=0, allow_inf_nan=False)
    timeout_seconds: float = Field(30, gt=0, allow_inf_nan=False)


# docstr-coverage:excused `TODO(AE-392): document _RunpodInventory.`
class _RunpodInventory(Options):
    run_slug: str
    started_at: AwareDatetime
    pod_ids: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")]] = Field(max_length=1000)


# docstr-coverage:excused `TODO(AE-392): document _NoRedirect.`
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # docstr-coverage:excused `TODO(AE-392): document redirect_request.`
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]  # TODO(AE-393)
        return None


_HTTP = urllib.request.build_opener(_NoRedirect)


# docstr-coverage:excused `TODO(AE-392): document _timestamp.`
def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


@RESOURCE_PROVIDERS.register
# docstr-coverage:excused `TODO(AE-392): document Runpod.`
class Runpod(ResourceProvider):
    type_name = "runpod"
    Options = RunpodOptions  # type: ignore[assignment]  # TODO(AE-394)

    # docstr-coverage:excused `TODO(AE-392): document validate.`
    def validate(self, env: Mapping[str, str]) -> None:
        _require(env, self.options.api_key_env, self.options.run_slug_env)  # type: ignore[attr-defined]  # TODO(AE-394)
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", env[self.options.run_slug_env]):  # type: ignore[attr-defined]  # TODO(AE-394)
            raise InvalidDropInError(
                "runpod requires a run slug of 1-128 letters, digits, dots, underscores or hyphens"
            )

    # docstr-coverage:excused `TODO(AE-392): document read.`
    async def read(self, ctx: RunContext) -> ResourceSnapshot:
        snapshot, _ = await asyncio.to_thread(self.collect, ctx.state_dir, ctx.env, *_window(ctx))
        return snapshot

    # docstr-coverage:excused `TODO(AE-392): document _get.`
    def _get(self, api_key: str, deadline: float, path: str, query: dict | None = None) -> dict:
        url = "https://api.runpod.io/v2/" + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        request = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
        )
        try:
            with _HTTP.open(request, timeout=_remaining(deadline)) as response:
                raw = response.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as error:
            error.close()
            raise ValueError("Runpod resource request unavailable") from None
        except (OSError, TimeoutError):
            raise ValueError("Runpod resource request unavailable") from None
        if len(raw) > MAX_BYTES:
            raise ValueError("Runpod resource response too large")
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise TypeError("invalid Runpod resource response")
        return body

    # docstr-coverage:excused `TODO(AE-392): document _inventory.`
    def _inventory(self, state_dir: Path, started: datetime, slug: str) -> tuple[Path, _RunpodInventory]:
        key = hashlib.sha256(self.name.encode()).hexdigest()
        path = state_dir / "resources" / f"runpod-{key}.json"
        try:
            with path.open("rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
        except FileNotFoundError:
            return path, _RunpodInventory(run_slug=slug, started_at=started, pod_ids=[])
        if len(raw) > MAX_BYTES:
            raise ValueError("Runpod inventory too large")
        saved = _RunpodInventory.model_validate_json(raw)
        if saved.run_slug != slug or saved.started_at != started:
            raise ResourceReadError("Runpod inventory belongs to another run; use a new state directory")
        return path, saved

    # docstr-coverage:excused `TODO(AE-392): document _remember.`
    def _remember(self, path: Path, inventory: _RunpodInventory, identifiers: set[str]) -> None:
        saved = _RunpodInventory(
            run_slug=inventory.run_slug, started_at=inventory.started_at, pod_ids=sorted(identifiers)
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(saved.model_dump_json(indent=2))
                stream.flush()
                os.fsync(stream.fileno())
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)

    # docstr-coverage:excused `TODO(AE-392): document _discover.`
    def _discover(
        self, api_key: str, deadline: float, path: Path, inventory: _RunpodInventory
    ) -> tuple[set[str], dict[str, dict]]:
        known, live, seen, cursors = set(inventory.pod_ids), {}, set(), set()
        persisted = known.copy()
        query = {"includeClusterPods": "true", "limit": 100}
        for _ in range(MAX_PAGES):
            body = self._get(api_key, deadline, "pods", query)
            rows, pagination = body["pods"], body["pagination"]
            cursor, more = pagination["nextCursor"], pagination["hasNextPage"]
            if (
                not isinstance(rows, list)
                or type(more) is not bool
                or (more and (not isinstance(cursor, str) or not cursor or cursor in cursors))
                or (not more and cursor is not None)
            ):
                raise ValueError("invalid Runpod pod pagination")
            for row in rows:
                identifier = row["id"]
                if (
                    not isinstance(identifier, str)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", identifier)
                    or identifier in seen
                    or not isinstance(row.get("env", {}), dict)
                ):
                    raise ValueError("invalid or duplicated Runpod pod")
                seen.add(identifier)
                owned = row.get("env", {}).get("CRUX_RUN_SLUG") == inventory.run_slug
                if identifier in known and not owned:
                    raise ResourceReadError("A tracked Runpod pod changed ownership; do not share pods between runs")
                if owned:
                    known.add(identifier)
                    live[identifier] = row
            if known != persisted or not path.exists():
                self._remember(path, inventory, known)
                persisted = known.copy()
            if not more:
                return known, live
            cursors.add(cursor)
            query["cursor"] = cursor
        raise ValueError("Runpod pod pagination limit reached")

    def collect(  # noqa: DOC501, DOC503  # TODO(AE-392)
        self, state_dir: Path, env: Mapping[str, str], started: datetime, now: datetime
    ) -> tuple[ResourceSnapshot, list[str]]:
        """Read the dedicated pods' live rates and provider-reported billing for a study.

        :param state_dir: Trusted persistent state containing this provider's pod inventory.
        :param env: Credential and run ownership slug, named by the provider options.
        :param started: Immutable study start, timezone-aware.
        :param now: End of this measurement, timezone-aware.
        :returns: Measurements and tracked pod IDs. Cost is omitted until every pod has billing rows.
        """
        if started.utcoffset() is None or now.utcoffset() is None or now < started:
            raise ValueError("invalid resource time window")
        started, now = started.astimezone(UTC), now.astimezone(UTC)
        api_key = env[self.options.api_key_env]  # type: ignore[attr-defined]  # TODO(AE-394)
        deadline = time.monotonic() + self.options.timeout_seconds  # type: ignore[attr-defined]  # TODO(AE-394)
        slug = env[self.options.run_slug_env]  # type: ignore[attr-defined]  # TODO(AE-394)
        path, inventory = self._inventory(state_dir, started, slug)
        identifiers, live = self._discover(api_key, deadline, path, inventory)
        start = started.replace(minute=0, second=0, microsecond=0)
        end = now.replace(minute=0, second=0, microsecond=0)
        if end < now or end == start:
            end += timedelta(hours=1)
        totals = dict.fromkeys(("totalAmount", "gpuAmount", "cpuAmount", "diskAmount"), 0.0)
        billed_pods = running_pods = running_gpus = 0
        hourly = 0.0
        for identifier in sorted(identifiers):
            query = {
                "podId": identifier,
                "startTime": _timestamp(start),
                "endTime": _timestamp(end),
                "bucketSize": "hour",
            }
            body = self._get(api_key, deadline, "billing/pods", query)
            records, metadata = body["records"], body["metadata"]
            returned = metadata["query"]
            if (
                not isinstance(records, list)
                or type(metadata["recordCount"]) is not int
                or metadata["recordCount"] != len(records)
                or returned["podId"] != identifier
                or returned["bucketSize"] != "hour"
                or datetime.fromisoformat(returned["startTime"]) != start
                or datetime.fromisoformat(returned["endTime"]) != end
            ):
                raise ValueError("Runpod billing response does not match the request")
            seen = set()
            for row in records:
                first, last = datetime.fromisoformat(row["startTime"]), datetime.fromisoformat(row["endTime"])
                if (
                    row["podId"] != identifier
                    or first.utcoffset() is None
                    or last.utcoffset() is None
                    or not start <= first < last <= end
                    or (first, last) in seen
                ):
                    raise ValueError("Runpod returned duplicated or unattributed billing")
                seen.add((first, last))
                for field in totals:
                    totals[field] += _number(row[field])
            billed_pods += bool(records)
            pod = live.get(identifier)
            if pod is None:
                continue
            hourly += _number(pod["cost"])
            if pod["status"] == "RUNNING":
                running_pods += 1
                count = pod.get("gpu", {}).get("count", 0)
                if type(count) is not int or count < 0:
                    raise ValueError("invalid Runpod GPU count")
                running_gpus += count
        metrics = {
            "running_pods": ResourceMetric(value=running_pods, unit="pods"),
            "running_gpus": ResourceMetric(value=running_gpus, unit="GPUs"),
            "current_hourly_usd": ResourceMetric(value=hourly, unit="USD/hour"),
        }
        note = (
            f"Runpod billing window {_timestamp(start)} to {_timestamp(end)} (end exclusive); "
            f"create pods with env CRUX_RUN_SLUG={slug} to attribute them to this run. "
            f"Tracking {len(identifiers)} persisted pod IDs, including terminated pods; "
            "force budget_status after creating a short-lived pod, before terminating it. "
            "Hour buckets can include time before the run started; use a unique slug and dedicated pods. "
            "Current resources are live; billed totals may lag and GPU-hours are unavailable."
        )
        if billed_pods == len(identifiers):
            for field, key in zip(totals, ("cost_usd", "gpu_cost_usd", "cpu_cost_usd", "disk_cost_usd"), strict=True):
                metrics[key] = ResourceMetric(value=totals[field], unit="USD")
        else:
            note += " Billing pending for one or more pods; total cost is unknown."
        return ResourceSnapshot(as_of=now, metrics=metrics, note=note), sorted(identifiers)
