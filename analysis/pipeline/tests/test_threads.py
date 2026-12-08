"""Check that Silver threads use durable evidence and report unresolved observations."""

from collections.abc import Iterator

import duckdb
import pytest
from analysis.pipeline.threads import add_threads


@pytest.fixture
def db() -> Iterator[duckdb.DuckDBPyConnection]:
    """Provide the Silver schema columns required for thread resolution.

    :yields: A fresh in-memory database.
    """
    with duckdb.connect() as connection:
        connection.execute("""
            create table int_observations (
                project_id varchar, observation_id varchar, trace_id varchar, session_id varchar,
                parent_observation_id varchar, name varchar, type varchar, input_payload_id varchar,
                start_time timestamptz, end_time timestamptz
            );
            create table int_payloads (payload_id varchar, body varchar);
            create table int_tags (tag_id varchar, namespace varchar, name varchar, value_type varchar, value_json varchar);
            create table int_tag_assignments (project_id varchar, entity_type varchar, entity_id varchar,
                                              tag_id varchar, origin varchar);
        """)
        yield connection


def test_sdk_resume_does_not_merge_by_role(db: duckdb.DuckDBPyConnection) -> None:
    """Join delegate resumes by task and keep distinct tasks and foreground spans separate.

    :param db: Isolated fixture database.
    """
    db.execute("""
        insert into int_observations
        select 'project', id, trace, 'shared_session', parent, name, kind, null, null, null
        from (values
            ('w1', 'a', null, 'delegate:assistant:019abf00000070008000000000000001', 'CHAIN'),
            ('w2', 'b', null, 'delegate:assistant:019abf00000070008000000000000001', 'CHAIN'),
            ('w3', 'b', null, 'delegate:assistant:019abf00000070008000000000000002', 'CHAIN'),
            ('w4', 'b', null, 'delegate:other:019abf00000070008000000000000001', 'CHAIN')
        ) w(id, trace, parent, name, kind);
        insert into int_observations
        select project_id, observation_id || local.id, trace_id, session_id, observation_id || local.parent,
               local.name, local.kind, null, null, null
        from int_observations cross join (values
            ('a', '', 'assistant', 'AGENT'), ('t', 'a', 'turn', 'SPAN'),
            ('r', 't', 'response', 'GENERATION'), ('tool', 't', 'lookup', 'TOOL')
        ) local(id, parent, name, kind);
    """)
    add_threads(db)
    assert db.sql("""
        select t.thread_kind, count(distinct o.trace_id), count(*) from int_threads t
        join int_thread_observations m using (project_id, thread_id)
        join int_observations o using (project_id, observation_id)
        group by t.thread_id, t.thread_kind order by t.thread_kind desc, count(distinct o.trace_id) desc
    """).fetchall() == [("sdk_delegate_task", 2, 10), ("sdk_delegate_task", 1, 5), ("sdk_agent_execution", 1, 4)]
    assert db.execute("""
        select anchor_observation_id, assignment_evidence from int_thread_observations where observation_id = 'w2tool'
    """).fetchall() == [("w2a", "sdk_delegate_workflow")]


def test_codex_native_identity_and_dispatch_ownership(db: duckdb.DuckDBPyConnection) -> None:
    """Join proven Codex resumes, leave dispatch with PI, and refuse conflicting native IDs.

    :param db: Isolated fixture database.
    """
    db.execute("""
        insert into int_observations
        select 'project', id, trace, 'same', parent, name, kind, payload, null, null
        from (values
            ('pi', 'a', null, 'pi', 'AGENT', null),
            ('turn', 'a', 'pi', 'turn', 'SPAN', null),
            ('response', 'a', 'turn', 'response', 'GENERATION', null),
            ('dispatch', 'a', 'turn', 'worker', 'TOOL', null),
            ('first', 'a', 'dispatch', 'worker', 'GENERATION', null),
            ('first_usage', 'a', 'first', 'worker:usage', 'GENERATION', 'p1'),
            ('resumed', 'b', null, 'worker', 'GENERATION', null),
            ('resumed_usage', 'b', 'resumed', 'codex:usage', 'SPAN', 'p2'),
            ('native', 'c', null, 'Codex Turn', 'AGENT', null),
            ('event', 'c', 'native', 'result', 'TOOL', null),
            ('conflict', 'a', 'dispatch', 'worker', 'GENERATION', null),
            ('conflict_u1', 'a', 'conflict', 'worker:usage', 'GENERATION', 'p1'),
            ('conflict_u2', 'a', 'conflict', 'worker:usage', 'GENERATION', 'p3'),
            ('fallback', 'a', 'dispatch', 'worker', 'GENERATION', null),
            ('fallback_event', 'a', 'fallback', 'codex:reasoning', 'SPAN', null)
        ) o(id, trace, parent, name, kind, payload);
        insert into int_payloads values
            ('p1', '{"thread_id":"native-thread","turn_id":"first"}'),
            ('p2', '{"thread_id":"native-thread","turn_id":"second"}'),
            ('p3', '{"thread_id":"different-thread","turn_id":"third"}');
        insert into int_tags values ('tag', 'metadata', 'codex.thread_id', 'str', '"native-thread"');
        insert into int_tag_assignments values ('project', 'observation', 'native', 'tag', 'metadata');
    """)
    add_threads(db)
    assert db.sql("""
        select m.observation_id, t.thread_kind, t.source_id, m.assignment_evidence
        from int_thread_observations m left join int_threads t using (project_id, thread_id)
        where m.observation_id in ('dispatch', 'first', 'resumed', 'native', 'event', 'conflict_u1', 'fallback')
        order by m.observation_id
    """).fetchall() == [
        ("conflict_u1", None, None, "ambiguous_native_thread"),
        ("dispatch", "pi_session", "same", "pi_agent_session"),
        ("event", "codex", "native-thread", "codex_native_id"),
        ("fallback", "coding_execution", "fallback", "coding_child"),
        ("first", "codex", "native-thread", "codex_native_id"),
        ("native", "codex", "native-thread", "codex_native_id"),
        ("resumed", "codex", "native-thread", "codex_native_id"),
    ]


def test_missing_or_invalid_ancestry_is_explicit(db: duckdb.DuckDBPyConnection) -> None:
    """Keep every observation, decline cross-trace links, and terminate on cycles.

    :param db: Isolated fixture database.
    """
    db.execute("""
        insert into int_observations
        select project, id, trace, 'shared', parent, id, kind, null, null, null
        from (values
            ('p', 'root', 'a', null, 'CHAIN'),
            ('p', 'orphan', 'a', 'missing', 'TOOL'),
            ('p', 'foreign_trace', 'b', 'root', 'TOOL'),
            ('p', 'loop1', 'a', 'loop2', 'SPAN'),
            ('p', 'loop2', 'a', 'loop1', 'SPAN'),
            ('p', 'wrapper', 'a', 'root', 'AGENT'),
            ('p', 'wrapper_child', 'a', 'wrapper', 'TOOL'),
            ('q', 'root', 'a', null, 'CHAIN')
        ) o(project, id, trace, parent, kind);
    """)
    add_threads(db)
    assert db.execute("select count(*) from int_threads").fetchall() == [(0,)]
    assert db.sql("""
        select observation_id, assignment_evidence from int_thread_observations where thread_id is null
        order by project_id, observation_id
    """).fetchall() == [
        ("foreign_trace", "missing_parent"),
        ("loop1", "parent_cycle"),
        ("loop2", "parent_cycle"),
        ("orphan", "missing_parent"),
        ("root", "no_thread_owner"),
        ("wrapper", "unrecognized_agent"),
        ("wrapper_child", "unrecognized_agent"),
        ("root", "no_thread_owner"),
    ]
