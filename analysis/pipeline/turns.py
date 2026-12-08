"""Materialize ordered PI request snapshots and their deltas in a Silver DuckDB."""

import json
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
from typing import Any, NamedTuple

import duckdb

TURN_TABLES = ("int_turns", "int_turn_items", "int_turn_tools")
_PI_GENERATIONS = """
    select o.project_id, o.observation_id, o.trace_id, o.session_id,
           o.name, o.start_time, o.end_time, o.level, o.model_key,
           o.input_usage, o.output_usage, o.input_payload_id, o.output_payload_id
    from int_observations o
    join int_observations t
      on t.project_id = o.project_id and t.observation_id = o.parent_observation_id
    join int_observations a
      on a.project_id = t.project_id and a.observation_id = t.parent_observation_id
    where o.type = 'GENERATION' and o.name in ('response', 'compaction:pi')
      and t.name = 'turn' and a.name = 'pi'
"""
_SCHEMA = """
    create table int_turns (
        project_id varchar, observation_id varchar, trace_id varchar, session_id varchar,
        start_time timestamptz, end_time timestamptz, level varchar, model_key varchar,
        input_usage bigint, output_usage bigint, input_payload_id varchar, output_payload_id varchar,
        turn_number bigint, usable_turn_number bigint, snapshot_status varchar,
        previous_observation_id varchar, compared_observation_id varchar, skipped_snapshots bigint,
        compaction_observation_ids varchar[],
        item_ids varchar[], item_classes varchar[], tool_ids varchar[],
        baseline_item_count bigint, new_item_count bigint, retained_item_count bigint,
        removed_item_count bigint, summary_item_id varchar, fresh_context_item_id varchar,
        primary key (project_id, observation_id)
    );
    create table int_turn_items (item_id varchar primary key, body json not null);
    create table int_turn_tools (tool_id varchar primary key, body json not null);
    create view int_turn_messages as
        select project_id, observation_id, item_position, item_id, item_class, body
        from (
            select project_id, observation_id, generate_subscripts(item_ids, 1) as item_position,
                   unnest(item_ids) as item_id, unnest(item_classes) as item_class
            from int_turns
        ) join int_turn_items using (item_id);
"""


class Generation(NamedTuple):
    """Carry generation metadata and source payload references in query order."""

    project_id: str
    observation_id: str
    trace_id: str
    session_id: str | None
    name: str
    start_time: datetime | None
    end_time: datetime | None
    level: str | None
    model_key: str | None
    input_usage: int | None
    output_usage: int | None
    input_payload_id: str | None
    output_payload_id: str | None

    @property
    def conversation(self) -> tuple[str, str, str]:
        """Return a scope key that crosses traces only for a known session."""
        if self.session_id:
            return self.project_id, "session", self.session_id
        return self.project_id, "trace", self.trace_id

    def turn_metadata(self) -> tuple:
        """Select source metadata for a turn.

        :returns: Generation metadata without the constant generation name.
        """
        return (*self[:4], *self[5:])


class Bodies:
    """Canonicalize JSON objects and batch unique bodies for each dictionary."""

    def __init__(self) -> None:
        """Initialize separate item/tool hash sets and pending inserts."""
        self.seen: dict[str, set[str]] = {table: set() for table in TURN_TABLES[1:]}
        self.pending: dict[str, list[tuple[str, str]]] = {table: [] for table in self.seen}

    def intern(self, table: str, value: dict) -> str:
        """Hash canonical UTF-8 JSON and queue the body on first occurrence.

        :param table: Item or tool dictionary to update.
        :param value: Captured request item or tool object.
        :returns: SHA-256 identifier of the canonical JSON.
        """
        body = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        body_id = sha256(body.encode("utf-8")).hexdigest()
        if body_id not in self.seen[table]:
            self.seen[table].add(body_id)
            self.pending[table].append((body_id, body))
        return body_id

    def flush(self, destination: duckdb.DuckDBPyConnection) -> None:
        """Write queued bodies to the output DB and release their text from memory.

        :param destination: Writable connection to the staged Silver database.
        """
        for table, rows in self.pending.items():
            if rows:
                ids, bodies = zip(*rows)
                destination.execute(f"insert into {table} select unnest(?), unnest(?)::json", [list(ids), list(bodies)])
                rows.clear()


def parse_snapshot(body: str | None) -> tuple[str, list[dict] | None, list[dict] | None]:
    """Decode a PI request without treating missing inputs as empty requests.

    :param body: Original captured JSON body, or None if unavailable.
    :returns: Status, ordered messages, and optional ordered tools.
    """
    if body is None:
        return "missing_payload", None, None
    try:
        request = json.loads(body)
    except ValueError:
        return "invalid_json", None, None
    if request is None:
        return "null_payload", None, None
    if not isinstance(request, dict) or not is_object_list(request.get("messages")):
        return "unsupported_messages", None, None
    tools = request.get("tools")
    return "usable", request["messages"], tools if is_object_list(tools) else None


def is_object_list(value: Any) -> bool:
    """Check whether a JSON value is an array containing only objects.

    :param value: Decoded JSON value.
    :returns: Whether the value is a list containing only objects.
    """
    return isinstance(value, list) and all(isinstance(item, dict) for item in value)


def user_text(item: dict) -> str:
    """Read plain-string text from a user message, or return an empty string.

    :param item: A captured message object.
    :returns: Plain user text or an empty string.
    """
    content = item.get("content")
    return content if item.get("role") == "user" and isinstance(content, str) else ""


def is_fresh_context(item: dict) -> bool:
    """Recognize the SDK's separately injected research and resource context.

    :param item: A captured message object.
    :returns: Whether the message matches the SDK context format.
    """
    text = user_text(item)
    return text.startswith("<research_context>") and "\n<resource_status>" in text


class Conversation:
    """Track the preceding response and last usable request in one PI stream."""

    def __init__(self, compactions: list[Generation]) -> None:
        """Initialize counters and the chronological compaction queue.

        :param compactions: Successful compactions with known completion times.
        """
        self.compactions = iter(compactions)
        self.next_compaction = next(self.compactions, None)
        self.previous_id: str | None = None
        self.usable_id: str | None = None
        self.usable_start: datetime | None = None
        self.prior_items: Counter[str] = Counter()
        self.turn_number = self.usable_number = self.skipped = 0

    def take_compactions(self, start: datetime | None) -> list[str]:
        """Consume successful compactions after the comparison point and by this request.

        :param start: Start of the current usable request.
        :returns: Ordered compaction observation IDs.
        """
        evidence = []
        while (event := self.next_compaction) and start is not None:
            assert event.end_time is not None
            if event.end_time > start:
                break
            if self.usable_start is not None and event.end_time > self.usable_start:
                evidence.append(event.observation_id)
            self.next_compaction = next(self.compactions, None)
        return evidence

    def turn(self, response: Generation, body: str | None, bodies: Bodies) -> tuple:
        """Derive a turn row and advance the appropriate predecessor pointers.

        :param response: Source response generation.
        :param body: Captured request or None.
        :param bodies: Item and tool dictionaries to update.
        :returns: Values in the order of the turn table columns.
        """
        status, messages, tools = parse_snapshot(body)
        self.turn_number += 1
        prior = self.previous_id
        self.previous_id = response.observation_id
        metadata = (*response.turn_metadata(), self.turn_number)
        if messages is None:
            self.skipped += 1
            return (*metadata, None, status, prior, None, None, *([None] * 10))

        comparison = self.usable_id
        evidence = self.take_compactions(response.start_time)
        ids = [bodies.intern("int_turn_items", item) for item in messages]
        classes = self.classify(messages, ids)
        counts = Counter(classes)
        removed = self.prior_items.total()
        tool_ids = None if tools is None else [bodies.intern("int_turn_tools", tool) for tool in tools]
        skipped = self.skipped
        self.prior_items = Counter(item for item, kind in zip(ids, classes) if kind != "fresh_context")
        self.usable_id = response.observation_id
        self.usable_start = response.start_time
        self.usable_number += 1
        self.skipped = 0
        return (
            *metadata,
            self.usable_number,
            status,
            prior,
            comparison,
            skipped,
            evidence,
            ids,
            classes,
            tool_ids,
            counts["baseline"],
            counts["new"],
            counts["retained"],
            None if comparison is None else removed,
            ids[0] if counts["summary"] else None,
            ids[-1] if counts["fresh_context"] else None,
        )

    def classify(self, messages: list[dict], ids: list[str]) -> list[str]:
        """Consume earlier counts in request order and label each current occurrence.

        :param messages: Ordered request messages.
        :param ids: Canonical hashes in the same order.
        :returns: One classification per message occurrence.
        """
        if self.usable_id is None:
            return ["baseline"] * len(ids)
        classes = []
        for index, (item, item_id) in enumerate(zip(messages, ids)):
            if index == len(ids) - 1 and is_fresh_context(item):
                classes.append("fresh_context")
            elif self.prior_items[item_id] > 0:
                self.prior_items[item_id] -= 1
                classes.append("retained")
            elif index == 0 and user_text(item).startswith("# Previous conversation summary\n"):
                classes.append("summary")
            else:
                classes.append("new")
        return classes


def read_compactions(source: duckdb.DuckDBPyConnection) -> dict[tuple[str, str, str], list[Generation]]:
    """Index PI compactions with positive usage, no error, and a known completion time.

    :param source: Cursor holding the selected PI generations.
    :returns: Ordered compaction events by conversation.
    """
    result = defaultdict(list)
    rows = source.execute("""
        select * from pi_generations where name = 'compaction:pi' and input_usage > 0
          and level is distinct from 'ERROR' and end_time is not null
        order by end_time, observation_id
    """).fetchall()
    for row in rows:
        event = Generation(*row)
        result[event.conversation].append(event)
    return result


def add_turns(destination: duckdb.DuckDBPyConnection) -> None:
    """Append turn tables and the message view without changing original relations.

    :param destination: Writable connection to a private, staged Silver DB.
    """
    with destination.cursor() as source:
        source.execute(f"create temp table pi_generations as {_PI_GENERATIONS}")
        compactions = read_compactions(source)
        conversations: dict[tuple[str, str, str], Conversation] = {}
        destination.execute(_SCHEMA)
        bodies = Bodies()
        rows = source.execute("""
            select g.*, p.body from pi_generations g
            left join int_payloads p on p.payload_id = g.input_payload_id
            where g.name = 'response'
            order by g.start_time nulls last, g.observation_id, g.project_id
        """)
        while batch := rows.fetchmany(128):
            turns = []
            for *metadata, body in batch:
                response = Generation(*metadata)
                key = response.conversation
                if key not in conversations:
                    conversations[key] = Conversation(compactions.get(key, []))
                turns.append(conversations[key].turn(response, body, bodies))
            bodies.flush(destination)
            placeholders = ", ".join(["?"] * len(turns[0]))
            destination.executemany(f"insert into int_turns values ({placeholders})", turns)
