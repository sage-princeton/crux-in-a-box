"""Check graph evidence identity, timestamp semantics, and safe HTML embedding."""

import json
import re

import duckdb
import pytest
from analysis.build_subagent_network import SubagentNetwork, render_html, text_excerpt


def test_graph_uses_explicit_dispatch_and_deduplicates_messages() -> None:
    """Follow parentage, retain actual send time, and ignore mirrored deliveries."""
    with duckdb.connect() as connection:
        connection.execute(
            "create table int_observations(project_id varchar,observation_id varchar,parent_observation_id varchar,"
            "trace_id varchar,name varchar,type varchar,start_time timestamptz,end_time timestamptz,"
            "environment varchar,input_payload_id varchar,output_payload_id varchar)"
        )
        connection.execute("create table int_payloads(payload_id varchar,body varchar)")
        payloads = {
            "brief": {"brief": "# Task: Verify the data"},
            "receipt": {"id": "task-1", "name": "worker_a", "status": "running"},
            "message": {
                "data": {
                    "id": "message-1",
                    "task_id": "task-1",
                    "recipient": "pi",
                    "kind": "progress",
                    "created_at": "2026-11-19T00:05:00Z",
                    "text": "Finished checks",
                }
            },
            "completed": {"data": {"id": "task-1", "status": "completed", "updated_at": "2026-11-19T00:06:00Z"}},
            "running": {"data": {"id": "task-1", "status": "running", "updated_at": "2026-11-19T00:02:00Z"}},
            "empty": None,
        }
        connection.executemany(
            "insert into int_payloads values (?,?)", [(key, json.dumps(value)) for key, value in payloads.items()]
        )
        for identity, parent, name, kind, inputs, output in [
            ("pi", None, "pi", "AGENT", None, None),
            ("turn", "pi", "turn", "CHAIN", None, None),
            ("call", "turn", "worker_a", "TOOL", "brief", "receipt"),
            ("sent", "turn", "delegate:sent", "SPAN", None, "message"),
            ("sent-again", "turn", "delegate:sent", "SPAN", None, "message"),
            ("delivered", "turn", "delegate:delivered", "SPAN", None, "message"),
            ("completed", "turn", "delegate:completed", "SPAN", None, "completed"),
            ("running", "turn", "delegate:running", "SPAN", None, "running"),
            ("empty", "turn", "delegate:empty", "SPAN", None, "empty"),
        ]:
            connection.execute(
                "insert into int_observations values ('project',?,?,'trace',?,?,'2026-11-19T00:00:00Z',NULL,'test',?,?)",
                [identity, parent, name, kind, inputs, output],
            )
        graph = SubagentNetwork(connection).build()

    assert graph["meta"]["dispatches"] == graph["meta"]["messages"] == 1
    assert graph["tasks"][0]["caller"] == "pi" and graph["tasks"][0]["status"] == "completed"
    dispatch, message = graph["events"]
    assert (dispatch["source"], dispatch["target"]) == ("pi", "worker_a")
    assert (message["source"], message["target"]) == ("worker_a", "pi")
    assert message["time"] - dispatch["time"] == 300_000
    assert "observation=sent" in message["url"]


@pytest.mark.parametrize("view", ["network", "timeline"])
def test_embedded_source_text_cannot_close_the_data_script(view: str) -> None:
    """Keep dangerous source text intact as data without creating executable HTML.

    :param view: Supported graph layout receiving the same source data.
    """
    data = {"title": '</script><script>alert("source")</script>'}
    markup = render_html(data, "/* trusted test bundle */", view)
    script = re.search(r'<script id="network-data" type="application/json">(.*?)</script>', markup, re.DOTALL)
    assert script is not None and "<" not in script.group(1)
    assert json.loads(script.group(1)) == data


def test_excerpts_redact_known_keys_and_long_opaque_tokens() -> None:
    """Avoid exposing credential-shaped source values in chart summaries."""
    assert text_excerpt("key sk-" + "a" * 32 + " token " + "b" * 100) == "key [redacted] token [redacted]"
