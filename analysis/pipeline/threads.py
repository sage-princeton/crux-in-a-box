"""Resolve Silver thread membership from telemetry IDs and observation ancestry."""

import re
from collections import defaultdict
from typing import NamedTuple

import duckdb
import pyarrow as arrow

from .records import fingerprint

THREAD_TABLES = ("int_threads", "int_thread_observations")
_TASK = re.compile(r"delegate:([^:]+):([0-9a-f]{32})")
_OBSERVATIONS = """
    select project_id, observation_id, trace_id, session_id, parent_observation_id, name, type
    from int_observations
"""
_CODEX_METADATA = """
    select a.project_id, a.entity_id, json_extract_string(t.value_json, '$')
    from int_tag_assignments a join int_tags t using (tag_id)
    where a.entity_type = 'observation' and a.origin = 'metadata' and t.namespace = 'metadata'
      and t.name in ('codex.thread_id', 'attributes.codex.thread_id',
                     'attributes.langfuse.observation.metadata.codex.thread_id')
      and t.value_type = 'str' and trim(json_extract_string(t.value_json, '$')) <> ''
"""
_WORKER_USAGE = """
    with usage_observations as (
        select distinct p.project_id, p.observation_id, u.input_payload_id
        from int_observations u join int_observations p
          on p.project_id = u.project_id and p.trace_id = u.trace_id and p.observation_id = u.parent_observation_id
        where p.type = 'GENERATION' and (
            (u.type = 'GENERATION' and u.name = p.name || ':usage')
            or (u.type = 'SPAN' and u.name in ('codex:usage', 'codex:turn_retry', 'codex:reasoning', 'codex:agentMessage'))
        )
    ), decoded as (
        select u.project_id, u.observation_id, try_cast(p.body as json) as request
        from usage_observations u left join int_payloads p on p.payload_id = u.input_payload_id
    )
    select project_id, observation_id,
        case when json_type(request, '$.thread_id') = 'VARCHAR' and json_type(request, '$.turn_id') = 'VARCHAR'
        then nullif(trim(json_extract_string(request, '$.thread_id')), '') end
    from decoded
"""


class Observation(NamedTuple):
    """Carry the snapshot-local observation fields needed to resolve ancestry."""

    project_id: str
    observation_id: str
    trace_id: str
    session_id: str | None
    parent_id: str | None
    name: str | None
    kind: str | None


class Membership(NamedTuple):
    """Record resolved or unresolved membership and the observation providing evidence."""

    thread_id: str | None
    anchor_observation_id: str | None
    assignment_evidence: str


class ThreadResolver:
    """Index identity signals once, then resolve observations to the nearest owner."""

    def __init__(self, db: duckdb.DuckDBPyConnection) -> None:
        """Index structural and native identity evidence from the staged snapshot.

        :param db: Connection to the verified Silver database.
        """
        self.observations = {(p, o): Observation(p, o, *rest) for p, o, *rest in db.execute(_OBSERVATIONS).fetchall()}
        self.memberships: dict[tuple[str, str], Membership] = {}
        self.threads: dict[tuple[str, str, str], str] = {}
        signals: dict[tuple[str, str], set[str]] = defaultdict(set)
        workers = set()
        for p, o, native_id in db.execute(_CODEX_METADATA).fetchall():
            signals[p, o].add(native_id)
        for p, o, native_id in db.execute(_WORKER_USAGE).fetchall():
            workers.add((p, o))
            if native_id:
                signals[p, o].add(native_id)
        for key in workers | signals.keys():
            if key in self.observations:
                self._assign_codex(self.observations[key], signals[key])
        for observation in self.observations.values():
            if observation.kind != "GENERATION" or observation.name not in {"response", "compaction:pi"}:
                continue
            turn = self._parent(observation)
            agent = self._parent(turn) if turn and turn.name == "turn" else None
            if agent and (agent.name == "pi" or (observation.name == "response" and agent.kind == "AGENT")):
                self._assign_sdk(agent)

    def _parent(self, observation: Observation) -> Observation | None:
        """Return a present parent in the same project and trace.

        :param observation: Child whose declared parent may be outside this export.
        :returns: A verified local parent, if present.
        """
        parent = self.observations.get((observation.project_id, observation.parent_id or ""))
        return parent if parent and parent.trace_id == observation.trace_id else None

    def _assign(self, observation: Observation, kind: str, scope: str, evidence: str) -> None:
        """Register a stable thread and record its direct ownership evidence.

        :param observation: Observation supplying ownership evidence.
        :param kind: Namespace of the identity.
        :param scope: Source identity within the namespace.
        :param evidence: Reason this ownership was assigned.
        """
        key = (observation.project_id, kind, scope)
        if key not in self.threads:
            self.threads[key] = fingerprint(key)
        self.memberships[observation.project_id, observation.observation_id] = Membership(
            self.threads[key], observation.observation_id, evidence
        )

    def _assign_codex(self, observation: Observation, ids: set[str]) -> None:
        """Use a unique recorded native ID, or keep a proven execution separate.

        :param observation: Observation hit by direct metadata or adapter evidence.
        :param ids: Distinct native thread IDs recorded for this observation.
        """
        if len(ids) > 1:
            self.memberships[observation.project_id, observation.observation_id] = Membership(
                None, observation.observation_id, "ambiguous_native_thread"
            )
        elif ids:
            self._assign(observation, "codex", next(iter(ids)), "codex_native_id")
        else:
            self._assign(observation, "coding_execution", observation.observation_id, "coding_child")

    def _assign_sdk(self, agent: Observation) -> None:
        """Use PI session, a verified SDK task workflow, or a single SDK agent span.

        :param agent: Owner corroborated by its turn and generation descendants.
        """
        if (agent.project_id, agent.observation_id) in self.memberships:
            return
        if agent.name == "pi":
            if agent.session_id:
                self._assign(agent, "pi_session", agent.session_id, "pi_agent_session")
            elif agent.trace_id:
                self._assign(agent, "pi_trace", agent.trace_id, "pi_agent_trace")
            return
        parent = self._parent(agent)
        task = _TASK.fullmatch(parent.name or "") if parent and parent.kind == "CHAIN" else None
        if task and task[1] == agent.name:
            self._assign(agent, "sdk_delegate_task", task[2], "sdk_delegate_workflow")
            assert parent is not None
            self._assign(parent, "sdk_delegate_task", task[2], "sdk_delegate_workflow")
        else:
            self._assign(agent, "sdk_agent_execution", agent.observation_id, "sdk_agent_span")

    def resolve(self, observation: Observation) -> Membership:
        """Follow declared parents without crossing an unrecognized agent boundary.

        :param observation: Observation to classify.
        :returns: One membership, including an explicit reason if no thread is proven.
        """
        visited: set[tuple[str, str]] = set()
        cursor = observation
        while (key := (cursor.project_id, cursor.observation_id)) not in visited:
            if membership := self.memberships.get(key):
                break
            if cursor.kind == "AGENT":
                membership = Membership(None, cursor.observation_id, "unrecognized_agent")
                break
            if cursor.parent_id is None:
                membership = Membership(None, None, "no_thread_owner")
                break
            visited.add(key)
            parent = self._parent(cursor)
            if parent is None:
                membership = Membership(None, None, "missing_parent")
                break
            cursor = parent
        else:
            membership = Membership(None, None, "parent_cycle")
        for key in visited:
            self.memberships[key] = membership
        return membership


def add_threads(db: duckdb.DuckDBPyConnection) -> None:
    """Append a thread dimension and a complete observation membership table.

    :param db: Writable connection to a private, staged Silver database.
    """
    resolver = ThreadResolver(db)
    rows = []
    for (project_id, observation_id), observation in resolver.observations.items():
        rows.append(
            {"project_id": project_id, "observation_id": observation_id, **resolver.resolve(observation)._asdict()}
        )
    membership_columns = ("project_id", "observation_id", "thread_id", "anchor_observation_id", "assignment_evidence")
    memberships = arrow.Table.from_pylist(
        rows, schema=arrow.schema([(name, arrow.string()) for name in membership_columns])
    )
    threads = arrow.Table.from_pylist(
        [
            {"project_id": project, "thread_kind": kind, "source_id": scope, "thread_id": thread_id}
            for (project, kind, scope), thread_id in resolver.threads.items()
        ],
        schema=arrow.schema(
            [(name, arrow.string()) for name in ("project_id", "thread_kind", "source_id", "thread_id")]
        ),
    )
    db.register("thread_membership_rows", memberships)
    db.register("thread_identity_rows", threads)
    db.execute("create table int_thread_observations as select * from thread_membership_rows")
    db.execute("""
        create table int_threads as
        select t.*, count(*) as observation_count, count(distinct o.trace_id) as trace_count,
               min(o.start_time) as first_start_time, max(o.end_time) as last_end_time
        from thread_identity_rows t join int_thread_observations m using (project_id, thread_id)
        join int_observations o using (project_id, observation_id)
        group by all
    """)
    db.unregister("thread_membership_rows")
    db.unregister("thread_identity_rows")
