"""Join live native swarm work to its controller iteration before exporting selected fields."""

import bisect
import io
import json
import math
import os
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import UUID

from observations import Observation, span_id
from regular_files import open_regular


@dataclass(frozen=True)
class Iteration:
    """Trusted time interval and native coordinator identity for one CLI invocation."""

    number: int
    started: float
    ended: float | None
    phase: str
    status: str
    coordinator: str | None

    @property
    def scope(self) -> str:
        """Return the readable, stable trace name within the study."""
        return f"iteration-{self.number:06d}"


@dataclass
class AgentMessages:
    """User-visible inputs and reported work for a native conversation."""

    request: str = ""
    response: str = ""
    reports: dict[int, str] = field(default_factory=dict)

    def output(self) -> dict:
        """Return the latest public reply and recent authored board posts in board order.

        :returns: Display fields with content. Earlier posts keep their individual observations.
        """
        output = {}
        if self.reports:
            output["board_posts"] = [self.reports[key] for key in sorted(self.reports)[-8:]]
        if self.response:
            output["response"] = self.response  # type: ignore[assignment]  # TODO(AE-385)
        return output


class IterationTraces:
    """Project the controller journal, native roster, board, pre-tool events and terminal steps."""

    def __init__(self, state: Path, brain: Path, run: str, since: float):
        """Bind collection to one dedicated guest and run.

        :param state: Trusted journal, stdout and outbox directory.
        :param brain: Unprivileged native conversation directory.
        :param run: Langfuse session identifier.
        :param since: Earliest admitted event time.
        """
        self.state, self.brain, self.run, self.since = state, brain, run, since
        self.seen = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.coordinators = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.jobs = set()  # type: ignore[var-annotated]  # TODO(AE-385)
        self.task_offsets = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.starts = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.emitted_calls = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.root_status = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.rosters = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.layouts = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.messages = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.prompts = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.final_responses = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.actors = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.delegations = {}  # type: ignore[var-annotated]  # TODO(AE-385)
        self.displayed = {}  # type: ignore[var-annotated]  # TODO(AE-385)

    def iterations(self) -> list[Iteration]:
        """Read streamed attempts including interrupted attempts; leave legacy traces intact.

        :returns: Ordered attempts with known coordinator IDs from their first stdout event.
        """
        path = self.state / "iterations.sqlite"
        if not path.exists():
            return []
        with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as db:
            if "streamed" not in {row[1] for row in db.execute("PRAGMA table_info(iterations)")}:
                return []
            rows = db.execute(
                "SELECT number,started,ended,phase,status FROM iterations WHERE streamed=1 ORDER BY started"
            )
            result = []
            for number, started, ended, phase, status in rows:
                if number not in self.coordinators:
                    try:
                        with open_regular(self.state, f"iteration-{number:06d}.jsonl") as stream:
                            init = json.loads(stream.readline(128_000))
                        if init["event"] == "init":
                            self.coordinators[number] = str(UUID(init["conversation_id"]))
                    except (OSError, KeyError, ValueError, TypeError):
                        pass
                result.append(Iteration(number, started, ended, phase, status, self.coordinators.get(number)))
            return result

    def rows(self, relative: str, *, document=False, context=None):  # type: ignore[no-untyped-def]  # noqa: DOC107, DOC402, DOC405  # TODO(AE-383, AE-384)
        """Read changed native records through a symlink-safe directory walk.

        :param relative: Path beneath the dedicated brain directory.
        :param document: Read one JSON document instead of newline-delimited records.
        :param context: Revisit rows when parentage or pre-tool records arrive late.
        :returns: Parsed objects, excluding partial writes.
        """
        try:
            with open_regular(self.brain, relative) as stream:
                stat = os.fstat(stream.fileno())
                signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns, context)
                if self.seen.get(relative) == signature:
                    return
                if document:
                    yield json.load(stream)
                else:
                    for line in stream:
                        if not line.endswith(b"\n"):
                            return
                        try:
                            row = json.loads(line)
                            if isinstance(row, dict):
                                yield row
                        except (ValueError, UnicodeError):
                            continue
                self.seen[relative] = signature
        except (OSError, ValueError):
            return

    def event(  # type: ignore[no-untyped-def]  # noqa: DOC103, DOC106, DOC107  # TODO(AE-383, AE-384)
        self,
        ledger,
        iteration,
        conversation,
        key,
        name,
        stamp,
        parent=None,
        kind="event",
        status="DONE",
        *,
        snapshot=False,
        **fields,
    ) -> str:
        """Persist one deterministic node or event independent of the parent's lifetime.

        :param ledger: Shared delivery outbox.
        :param iteration: Trusted trace scope.
        :param conversation: Stable identity namespace.
        :param key: Unique observation key.
        :param name: Display name.
        :param stamp: Source timestamp.
        :param parent: Parent span ID.
        :param kind: Langfuse observation type.
        :param status: Event status.
        :param snapshot: Skip unchanged live summaries already published by this collector.
        :param fields: Native IO and metadata.
        :returns: Stable span ID.
        """
        if snapshot:
            identity = (conversation, key)
            version = (name, stamp, parent, kind, status, fields)
            if self.displayed.get(identity) == version:
                return span_id(self.run, conversation, key)
        item = Observation.record(
            self.run,
            conversation,
            key,
            name,
            stamp,
            scope=iteration.scope,
            parent=parent,
            observation_type=kind,
            fields=fields,
            status=status,
        )
        ledger.put(item)
        if snapshot:
            self.displayed[identity] = version
        return item.span["spanId"]

    def calls(self, conversation: str) -> dict:
        """Index native pre-tool calls by their exact future result step.

        :param conversation: Validated native UUID.
        :returns: Tool calls including typed arguments and capture time.
        """
        calls = self.starts.setdefault(conversation, {})
        for row in self.rows(f"{conversation}/.system_generated/logs/tabpfn-tool-starts.jsonl"):
            if (
                type(row.get("step")) is int
                and isinstance(row.get("time"), (float, int))
                and math.isfinite(row["time"])
                and isinstance(row.get("args"), dict)
                and isinstance(row.get("name"), str)
            ):
                calls[row["step"]] = row
        return calls

    def swarm(self, ledger, it: Iteration, root: str) -> dict:  # type: ignore[no-untyped-def]  # noqa: DOC107  # TODO(AE-383, AE-384)
        """Resolve roster IDs against the coordinator's exact named spawn calls and board.

        :param ledger: Shared outbox.
        :param it: Trusted iteration.
        :param root: Iteration root span.
        :returns: Conversation UUIDs mapped to their agent span IDs.
        """
        coordinator = it.coordinator
        if not coordinator:
            return {}
        directory = f"{coordinator}/.system_generated/swarm"
        roster_path = f"{directory}/members.json"
        for roster in self.rows(roster_path, document=True):
            if isinstance(roster, dict) and isinstance(roster.get("members"), dict):
                self.rosters[coordinator] = roster["members"]
        members = self.rosters.get(coordinator, {})
        calls = self.calls(coordinator)
        layout_version = (
            self.seen.get(roster_path),
            self.seen.get(f"{coordinator}/.system_generated/logs/tabpfn-tool-starts.jsonl"),
        )
        previous = self.layouts.get(coordinator)
        if previous and previous[0] == layout_version:
            _, handles, agents = previous
        else:
            agents = {coordinator: span_id(self.run, coordinator, "agent")}
            self.actors[coordinator] = ("coordinator", it.started, root, {})
            spawns = {}
            for step, call in calls.items():
                args = call["args"]
                if call["name"] == "swarm" and args.get("action") == "add" and isinstance(args.get("name"), str):
                    spawns[args["name"]] = (step, call)
            handles = {"coordinator": coordinator}
            for handle, member in members.items():
                try:
                    child = str(UUID(member["conversation_id"]))
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                handles[handle] = child
                if child == coordinator:
                    continue
                fields = {"metadata.conversation": child}
                parent, stamp = agents[coordinator], it.started
                if handle in spawns:
                    step, call = spawns[handle]
                    parent, stamp = span_id(self.run, coordinator, f"tool-{step}"), call["time"]
                    fields["input"] = call["args"].get("brief", "")
                    self.delegations[(coordinator, step)] = child
                self.actors[child] = (handle, stamp, parent, fields)
                agents[child] = span_id(self.run, child, "agent")
            self.layouts[coordinator] = layout_version, handles, agents
        for row in self.rows(f"{directory}/board.jsonl", context=tuple(sorted(handles.items()))):
            author, body = row.get("agent"), row.get("text")
            if (
                not isinstance(author, str)
                or author not in handles
                or not isinstance(body, str)
                or type(row.get("seq")) is not int
            ):
                continue
            target = re.match(r"^@([\w-]+)", body)
            recipient = target.group(1) if target else ""
            brief = row.get("kind") == "brief"
            owner = handles.get(recipient, coordinator) if brief else handles[author]
            fields = {"metadata.sender": author, "metadata.recipient": recipient, "input" if brief else "output": body}
            try:
                stamp = datetime.fromisoformat(row["time"]).timestamp()
            except (KeyError, TypeError, ValueError):
                continue
            if not brief:
                messages = self.messages.setdefault(owner, AgentMessages())
                messages.reports[row["seq"]] = fields["output"]
                if len(messages.reports) > 8:
                    del messages.reports[min(messages.reports)]
            self.event(
                ledger,
                it,
                coordinator,
                f"board-{row['seq']}",
                "worker.brief" if brief else "board.post",
                stamp,
                agents[owner],
                **fields,
            )
        return agents

    def conversation(self, ledger, conversation, it, parent, calls) -> None:  # type: ignore[no-untyped-def]  # noqa: DOC106, DOC107  # TODO(AE-383, AE-384)
        """Emit pre-tool starts then matching completed tool results and billable steps.

        :param ledger: Outbox.
        :param conversation: Native UUID.
        :param it: Iteration or None for a legacy conversation.
        :param parent: Agent span within the iteration.
        :param calls: Pre-tool records indexed by native step.
        """
        hook_path = f"{conversation}/.system_generated/logs/tabpfn-tool-starts.jsonl"
        version = (self.seen.get(hook_path), parent)
        if it and self.emitted_calls.get(conversation) != version:
            for step, call in calls.items():
                if (conversation, step) in self.delegations:
                    continue
                self.event(
                    ledger,
                    it,
                    conversation,
                    f"tool-{step}",
                    call["name"],
                    call["time"],
                    parent,
                    "tool",
                    "STARTED",
                    input=call["args"],
                )
            self.emitted_calls[conversation] = version
        path = f"{conversation}/.system_generated/logs/transcript.jsonl"
        for row in self.rows(path, context=version):
            if row.get("status") not in {"DONE", "ERROR", "CANCELLED"}:
                continue
            try:
                stamp = datetime.fromisoformat(row["created_at"]).timestamp()
                if stamp < self.since:
                    continue
                location = {"scope": it.scope, "parent": parent} if it else {}
                ledger.put(Observation.from_step(self.run, conversation, row, **location))
                step = row["step_index"]
                content = row.get("content")
                if it and conversation in self.actors and isinstance(content, str) and content.strip():
                    messages = self.messages.setdefault(conversation, AgentMessages())
                    if row["type"] == "PLANNER_RESPONSE":
                        messages.response = content
                    if row["type"] == "USER_INPUT" and not messages.request:
                        # Older controllers only have the native envelope. Require both boundaries
                        # before publishing it so CLI-added settings are never mistaken for user input.
                        match = re.match(r"\s*<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", content, re.DOTALL)
                        if match:
                            messages.request = match[1]
                if it and step in calls and row["type"] == "GENERIC" and isinstance(row.get("content"), str):
                    output = row["content"]
                    tool = span_id(self.run, conversation, f"tool-{step}")
                    completed = re.search(r"^Completed At: ([^\n]+)", output, re.MULTILINE)
                    if completed:
                        try:
                            stamp = datetime.fromisoformat(completed[1].strip()).timestamp()
                        except ValueError:
                            pass
                    self.event(
                        ledger,
                        it,
                        conversation,
                        f"result-{step}",
                        "tool.result",
                        stamp,
                        tool,
                        status=row["status"],
                        output=output,
                    )
                    if f"{conversation}/task-{step}" in output:
                        self.jobs.add((conversation, step, it.scope, tool))
            except (ValueError, TypeError, KeyError):
                continue

    def task_output(self, ledger) -> None:  # type: ignore[no-untyped-def]  # noqa: DOC106, DOC107  # TODO(AE-383, AE-384)
        """Publish bounded output for CLI commands returned as background tasks.

        :param ledger: Shared outbox receiving snapshots as the native log grows.
        """
        for conversation, step, scope, tool in self.jobs:
            path = f"{conversation}/.system_generated/tasks/task-{step}.log"
            try:
                with open_regular(self.brain, path) as stream:
                    stat = os.fstat(stream.fileno())
                    signature = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
                    if not stat.st_size or self.seen.get(path) == signature:
                        continue
                    # Resume at the last complete chunk when the CLI appends to this file.
                    # Re-emit its changing tail under the same span ID.
                    previous, offset, index = self.task_offsets.get(path, (None, 0, 0))
                    if previous is None or previous[0] != stat.st_ino or stat.st_size <= previous[2]:
                        offset, index = 0, 0
                    stamp = self.starts.get(conversation, {}).get(step, {}).get("time", stat.st_mtime)
                    with io.TextIOWrapper(stream, encoding="utf-8", errors="replace", newline="") as output:
                        output.seek(offset)
                        while content := output.read(32_768):
                            key = f"task-output-{step}" + (f"-{index}" if index else "")
                            ledger.put(
                                Observation.record(
                                    self.run,
                                    conversation,
                                    key,
                                    "task.output",
                                    stamp,
                                    scope=scope,
                                    parent=tool,
                                    fields={
                                        "output": content,
                                        "metadata.background": "true",
                                        "metadata.chunk_index": str(index),
                                    },
                                )
                            )
                            if len(content) < 32_768:
                                break
                            next_offset = output.tell()
                            if not output.read(1):
                                break
                            output.seek(next_offset)
                            offset, index = next_offset, index + 1
                    self.task_offsets[path] = signature, offset, index
                    self.seen[path] = signature
            except OSError:
                continue

    def collect(self, ledger) -> None:  # type: ignore[no-untyped-def]  # noqa: DOC106, DOC107  # TODO(AE-383, AE-384)
        """Publish open iteration trees and legacy usage without waiting for CLI exit.

        :param ledger: Shared durable outbox and cost ledger.
        """
        iterations = self.iterations()
        starts = [it.started for it in iterations]
        known = {}
        for it in iterations:
            root = span_id(self.run, it.scope, "start")
            if self.root_status.get(it.number) != it.status:
                if it.ended:
                    self.event(ledger, it, it.scope, "end", "iteration.finished", it.ended, root, status=it.status)
                self.root_status[it.number] = it.status
            for conversation, agent in self.swarm(ledger, it, root).items():
                known[conversation] = (it, agent)
        for directory in self.brain.iterdir():
            try:
                conversation = str(UUID(directory.name))
            except ValueError:
                continue
            it, parent = known.get(conversation, (None, None))  # type: ignore[assignment]  # TODO(AE-385)
            if it is None and starts:
                # Meter unregistered native helpers even if they never join the swarm.
                with_start = self.first_step(conversation)
                index = bisect.bisect_right(starts, with_start) - 1
                if index >= 0 and (not iterations[index].ended or with_start <= iterations[index].ended):
                    it = iterations[index]
                    parent = span_id(self.run, it.scope, "start")
            self.conversation(ledger, conversation, it, parent, self.calls(conversation) if it else {})
        for it in iterations:
            self.publish_messages(ledger, it)
        self.task_output(ledger)

    def final_response(self, it: Iteration) -> str:
        """Read the public response from a returned CLI, including text clipped in its transcript.

        :param it: Controller attempt associated with a native conversation.
        :returns: Public CLI response or an empty string for an unfinished or failed attempt.
        """
        if it.status != "returned" or not it.coordinator:
            return ""
        if it.number not in self.final_responses:
            try:
                with open_regular(self.state, it.scope + ".jsonl") as stream:
                    for line in stream:
                        if not line.endswith(b"\n"):
                            continue
                        envelope = json.loads(line)
                        result = envelope.get("result") or {}
                        if (
                            envelope.get("event") == "result"
                            and result.get("conversation_id") == it.coordinator
                            and isinstance(result.get("response"), str)
                        ):
                            self.final_responses[it.number] = result["response"]
                    self.final_responses.setdefault(it.number, "")
            except (ValueError, OSError):
                pass
        return self.final_responses.get(it.number, "")

    def publish_messages(self, ledger, it: Iteration) -> None:  # type: ignore[no-untyped-def]  # noqa: DOC107  # TODO(AE-383, AE-384)
        """Update the iteration, agent and delegate call with their own current input and output.

        :param ledger: Durable outbox shared with live metering.
        :param it: Controller iteration whose agent tree has just been collected.
        """
        if it.number not in self.prompts:
            try:
                with open_regular(self.state, it.scope + ".prompt") as stream:
                    self.prompts[it.number] = stream.read().decode()
            except (OSError, UnicodeError):
                pass
        coordinator = self.messages.get(it.coordinator, AgentMessages())
        prompt = self.prompts.get(it.number) or coordinator.request
        fields = {}
        if prompt:
            fields["input"] = prompt
        output = coordinator.output()
        if final := self.final_response(it):
            output["response"] = final
        if output:
            fields["output"] = output
        self.event(
            ledger,
            it,
            it.scope,
            "start",
            it.scope,
            it.started,
            status="STARTED",
            snapshot=True,
            **fields,
            **{"metadata.phase": it.phase},
        )
        if it.coordinator not in self.actors:
            return
        _, _, agents = self.layouts[it.coordinator]
        for conversation in agents:
            name, stamp, parent, initial = self.actors[conversation]
            data = dict(fields) if conversation == it.coordinator else dict(initial)
            output = self.messages.get(conversation, AgentMessages()).output()
            if conversation != it.coordinator and output:
                data["output"] = output
            self.event(ledger, it, conversation, "agent", name, stamp, parent, "agent", snapshot=True, **data)
        for step, call in self.starts.get(it.coordinator, {}).items():
            child = self.delegations.get((it.coordinator, step))
            if child is None:
                continue
            data = {"input": call["args"]}
            if output := self.messages.get(child, AgentMessages()).output():
                data["output"] = output
            self.event(
                ledger,
                it,
                it.coordinator,
                f"tool-{step}",
                "swarm",
                call["time"],
                agents[it.coordinator],
                "tool",
                "STARTED",
                snapshot=True,
                **data,
            )

    def first_step(self, conversation: str) -> float:
        """Read the first native timestamp for otherwise unattributed metering.

        :param conversation: Validated conversation UUID.
        :returns: Epoch seconds or zero before the first complete record.
        """
        try:
            with open_regular(self.brain, f"{conversation}/.system_generated/logs/transcript.jsonl") as stream:
                row = json.loads(stream.readline())
            return datetime.fromisoformat(row["created_at"]).timestamp()
        except (KeyError, OSError, TypeError, ValueError):
            return 0
