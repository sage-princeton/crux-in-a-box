"""Build an offline, evidence-linked subagent graph from the silver DuckDB file."""

import argparse
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

ROLE_PATTERN = r"^(worker_[a-h]|research_assistant(_[bc])?)$"
SECRET = re.compile(r"(?:AKIA|ASIA)[A-Z0-9]{16}|sk-(?:or-v1-|ant-)?[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]+")
OPAQUE_TOKEN = re.compile(r"[A-Za-z0-9_+/=-]{80,}")
Record = dict[str, Any]
TEMPLATES = {"network": "subagent_network.html", "timeline": "subagent_timeline.html"}


def text_excerpt(value: str, length: int = 260) -> str:
    """Return a short credential-scrubbed text excerpt suitable for the inspector.

    :param value: Source task heading or message.
    :param length: Maximum rendered character count.
    :returns: Plain text without known credential shapes.
    """
    scrubbed = OPAQUE_TOKEN.sub("[redacted]", SECRET.sub("[redacted]", value))
    return re.sub(r"\s+", " ", scrubbed).strip()[:length]


def timestamp(value: Any) -> float:
    """Normalize source datetimes and ISO strings to UTC epoch milliseconds.

    :param value: Timezone-aware datetime or ISO date string.
    :returns: JavaScript-compatible epoch milliseconds.
    """
    date = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    return date.timestamp() * 1000


class SubagentNetwork:
    """Extract dispatches and deduplicated messages with their source evidence."""

    def __init__(self, connection: duckdb.DuckDBPyConnection) -> None:
        """Bind the read-only database and load the narrow observation parent map.

        :param connection: Open silver database; never written by this extractor.
        """
        self.connection = connection
        connection.execute("SET TimeZone='UTC'")
        connection.execute("SET memory_limit='2GB'")
        rows = self._rows(
            "select project_id,observation_id,parent_observation_id,trace_id,name,type,start_time,end_time from int_observations"
        )
        self.observations = {row["observation_id"]: row for row in rows}
        self.projects = {row["project_id"] for row in rows}
        self.tasks: dict[str, Record] = {}
        self.events: list[Record] = []

    def _rows(self, sql: str, parameters: list[Any] | None = None) -> list[Record]:
        """Read named records for metadata, dispatch, and lifecycle queries.

        :param sql: Fixed extractor SQL, with bound source filters.
        :param parameters: Optional values for parameter placeholders.
        :returns: Rows keyed by selected column names.
        """
        result = self.connection.execute(sql, parameters or [])
        names = [column[0] for column in result.description]
        return [dict(zip(names, row)) for row in result.fetchall()]

    def _payloads(self, condition: str, parameters: list[Any] | None = None) -> list[Record]:
        """Read only dispatch and lifecycle values, excluding unrelated IO bodies.

        :param condition: Extractor-owned SQL predicate; never user input.
        :param parameters: Bound observation-name filters.
        :returns: Observation IDs with original input/output representations.
        """
        return self._rows(
            "select o.observation_id,p.body as input_body,q.body as output_body "
            "from int_observations o left join int_payloads p on p.payload_id=o.input_payload_id "
            "left join int_payloads q on q.payload_id=o.output_payload_id where " + condition,
            parameters,
        )

    def _caller(self, observation_id: str) -> str:
        """Resolve the nearest recorded agent or named delegate ancestor.

        :param observation_id: Observation whose parent chain identifies its caller.
        :returns: Exact agent role, or an explicit unknown label if ancestry is absent.
        """
        current = self.observations[observation_id]["parent_observation_id"]
        seen: set[str] = set()
        while current in self.observations and current not in seen:
            seen.add(current)
            row = self.observations[current]
            if row["type"] == "AGENT" or (row["type"] == "TOOL" and re.fullmatch(ROLE_PATTERN, row["name"])):
                return str(row["name"])
            current = row["parent_observation_id"]
        return "Unknown caller"

    def _event(self, row: Record, kind: str, source: str, target: str, task_id: str, at: Any) -> Record:
        """Create an edge occurrence with a precise Langfuse observation pointer.

        :param row: Source observation metadata.
        :param kind: Dispatch or recorded message kind.
        :param source: Caller role.
        :param target: Recipient role.
        :param task_id: Stable delegate task ID.
        :param at: Actual dispatch/message timestamp.
        :returns: JSON-compatible event with a trace and span permalink.
        """
        return {
            "id": row["observation_id"],
            "kind": kind,
            "source": source,
            "target": target,
            "task": task_id,
            "time": timestamp(at),
            "trace": row["trace_id"],
            "observation": row["observation_id"],
            "url": f"https://us.cloud.langfuse.com/project/{row['project_id']}/traces/{row['trace_id']}?observation={row['observation_id']}",
        }

    def _dispatches(self) -> None:
        """Create one task per explicit dispatch receipt and record every call."""
        for record in self._payloads("o.type='TOOL' and regexp_matches(o.name, ?)", [ROLE_PATTERN]):
            row = self.observations[record["observation_id"]]
            output = json.loads(record["output_body"])
            inputs = json.loads(record["input_body"])
            task_id, role = output["id"], output["name"]
            caller = self._caller(row["observation_id"])
            event = self._event(row, "dispatch", caller, role, task_id, row["start_time"])
            brief = str(inputs.get("brief", ""))
            heading = next((line.strip("# *") for line in brief.splitlines() if line.strip()), role)
            self.tasks[task_id] = {
                "id": task_id,
                "role": role,
                "caller": caller,
                "title": text_excerpt(heading),
                "status": output["status"],
                "start": event["time"],
                "last": event["time"],
                "trace": row["trace_id"],
                "observation": row["observation_id"],
                "url": event["url"],
            }
            self.events.append(event)

    def _lifecycle(self) -> None:
        """Apply the latest recorded task state and count each sent message once."""
        self.unmatched_messages = 0
        seen_messages: set[str] = set()
        for record in self._payloads("starts_with(o.name,'delegate:') and o.name != 'delegate:delivered'"):
            row = self.observations[record["observation_id"]]
            payload = json.loads(record["output_body"])
            if not isinstance(payload, dict):
                continue
            data = payload.get("data", {})
            if row["name"] == "delegate:sent":
                message_id, task_id = data["id"], data["task_id"]
                if message_id in seen_messages:
                    continue
                seen_messages.add(message_id)
                if task_id not in self.tasks or data.get("recipient") not in {"pi", "delegate"}:
                    self.unmatched_messages += 1
                    continue
                task = self.tasks[task_id]
                source, target = (
                    (task["role"], task["caller"]) if data["recipient"] == "pi" else (task["caller"], task["role"])
                )
                event = self._event(
                    row, data["kind"], source, target, task_id, data.get("created_at") or row["start_time"]
                )
                event.update(id=message_id, excerpt=text_excerpt(data.get("text", "")))
                self.events.append(event)
                continue
            observed_task = self.tasks.get(data.get("id"))
            if observed_task is not None and "status" in data:
                updated = timestamp(data.get("updated_at") or row["start_time"])
                if updated >= observed_task["last"]:
                    observed_task.update(status=data["status"], last=updated)

    def build(self) -> Record:
        """Extract the graph and reject ambiguous source identity before rendering.

        :returns: Tasks, edge occurrences, coverage counters, and run metadata.
        :raises ValueError: The database spans projects or contains no dispatches.
        """
        if len(self.projects) != 1:
            raise ValueError("Choose a single-project snapshot to preserve observation identity")
        self._dispatches()
        self._lifecycle()
        if not self.tasks:
            raise ValueError("No recorded subagent dispatch receipts found")
        self.events.sort(key=lambda event: (event["time"], event["id"]))
        run = self.connection.execute(
            "select environment from int_observations where environment is not null group by environment order by count(*) desc limit 1"
        ).fetchone()
        return {
            "tasks": list(self.tasks.values()),
            "events": self.events,
            "meta": {
                "run": run[0] if run else "CRUX run",
                "observations": len(self.observations),
                "dispatches": sum(event["kind"] == "dispatch" for event in self.events),
                "messages": sum(event["kind"] != "dispatch" for event in self.events),
                "unmatched_messages": self.unmatched_messages,
                "statuses": dict(Counter(task["status"] for task in self.tasks.values())),
                "generated_at": datetime.now(UTC).isoformat(),
            },
        }


def render_html(data: Record, library: str = "", view: str = "network") -> str:
    """Embed escaped graph data and a trusted library in the offline template.

    :param data: Extracted graph, without unfiltered source IO.
    :param library: Pinned vis-network standalone JavaScript bundle.
    :param view: Network or chronological lane layout.
    :returns: Complete HTML with JSON that cannot terminate its script element.
    :raises ValueError: The requested layout is not supported.
    """
    if view not in TEMPLATES:
        raise ValueError(f"Unsupported chart layout: {view}")
    template = Path(__file__).with_name("templates") / TEMPLATES[view]
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    return template.read_text().replace("/*__VIS_NETWORK__*/", library).replace("__NETWORK_DATA__", payload)


def main() -> None:
    """Read a silver snapshot and write a standalone HTML chart and adjacent JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--view", choices=TEMPLATES, default="network")
    parser.add_argument("--vis-js", type=Path, help="Pinned vis-network standalone UMD bundle (network view)")
    args = parser.parse_args()
    if args.view == "network" and args.vis_js is None:
        parser.error("--vis-js is required for the network view")
    with duckdb.connect(str(args.database.resolve()), read_only=True) as connection:
        data = SubagentNetwork(connection).build()
    data["meta"]["database"] = str(args.database.resolve())
    markup = render_html(data, args.vis_js.read_text() if args.vis_js else "", args.view)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(markup)
    args.output.with_suffix(".json").write_text(json.dumps(data, indent=2))
    print(json.dumps(dict(output=str(args.output.resolve()), tasks=len(data["tasks"]), **data["meta"])))


if __name__ == "__main__":
    main()
