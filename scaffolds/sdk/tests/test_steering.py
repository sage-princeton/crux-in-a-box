import asyncio  # noqa: D100  # TODO(AE-397)
import csv
import io
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from crux_scaffold.errors import InvalidDropInError, ToolError
from crux_scaffold.steering import Escalation, Steering, SteeringOptions, within_run
from crux_scaffold.telemetry import NullTelemetry


# docstr-coverage:excused `TODO(AE-397): document response.`
def response(*messages, cursor="", bot_name="", thread=""):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["MsgID", "UserID", "Text", "ThreadTs", "BotName", "Cursor"])
    for index, (ts, user, text) in enumerate(messages):
        writer.writerow([ts, user, text, thread, bot_name, cursor if index == len(messages) - 1 else ""])
    return SimpleNamespace(is_error=False, content=[SimpleNamespace(type="text", text=output.getvalue())])


# docstr-coverage:excused `TODO(AE-397): document Transport.`
class Transport:
    # docstr-coverage:excused `TODO(AE-397): document __init__.`
    def __init__(self, *responses):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        self.responses = list(responses)
        self.calls = []

    # docstr-coverage:excused `TODO(AE-397): document call_tool.`
    async def call_tool(self, name, arguments):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        self.calls.append((name, arguments))
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


# docstr-coverage:excused `TODO(AE-397): document Recorder.`
class Recorder(NullTelemetry):
    # docstr-coverage:excused `TODO(AE-397): document __init__.`
    def __init__(self):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        self.events = []

    # docstr-coverage:excused `TODO(AE-397): document record.`
    def record(self, name, kind, input, output):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        self.events.append((name, input, output))


# docstr-coverage:excused `TODO(AE-397): document make.`
def make(tmp_path, transport, telemetry=None, **options):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    policy = SteeringOptions(server="slack", channel_id="C123", after_ts="1.000000", **options)
    return Steering(policy, tmp_path, transport, telemetry or NullTelemetry())


# docstr-coverage:excused `TODO(AE-397): document test_paginated_history_is_ordered_filtered_and_durable.`
def test_paginated_history_is_ordered_filtered_and_durable(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    transport = Transport(
        response(("4.000000", "U_OP", "new\nline, comma"), cursor="page2"),
        response(("3.000000", "U_OTHER", "second"), ("2.000000", "U_OP", "first")),
        response(("4.000000", "U_OP", "new\nline, comma")),
    )
    steering = make(tmp_path, transport)
    asyncio.run(steering.poll())
    assert [m["text"] for m in steering.pending()] == ["first", "second", "new\nline, comma"]
    assert transport.calls[1][1]["cursor"] == "page2"
    assert transport.calls[1][1]["limit"] == ""
    steering.delivered("2.000000")
    restarted = make(tmp_path, transport)
    asyncio.run(restarted.poll())
    assert [m["ts"] for m in restarted.pending()] == ["3.000000", "4.000000"]
    assert restarted.state["cursor"] == "4.000000"
    assert len(restarted.state["inbox"]) == 3


# docstr-coverage:excused `TODO(AE-397): document test_thread_scan_traverses_all_pages_even_when_first_page_is_old.`
def test_thread_scan_traverses_all_pages_even_when_first_page_is_old(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    transport = Transport(
        response(("1.000000", "U_OP", "parent"), cursor="next"), response(("2.000000", "U_OP", "reply"))
    )
    steering = make(tmp_path, transport, thread_ts="1.000000")
    asyncio.run(steering.poll())
    assert len(transport.calls) == 2
    assert transport.calls[0][0] == "conversations_replies"
    assert transport.calls[1][1]["thread_ts"] == "1.000000"
    assert steering.pending()[0]["text"] == "reply"


# docstr-coverage:excused `TODO(AE-397): document test_failure_mid_scan_keeps_cursor_and_recovers_without_skipping.`
def test_failure_mid_scan_keeps_cursor_and_recovers_without_skipping(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    transport = Transport(
        response(("4.000000", "U_OP", "four"), cursor="next"),
        RuntimeError("transport credential must never be copied"),
        response(("4.000000", "U_OP", "four"), ("2.000000", "U_OP", "two")),
    )
    telemetry = Recorder()
    steering = make(tmp_path, transport, telemetry)
    asyncio.run(steering.poll())
    assert steering.state["cursor"] == "1.000000"
    assert steering.pending() == []
    assert "check" in steering.state["status"]
    asyncio.run(steering.poll())
    assert [m["ts"] for m in steering.pending()] == ["2.000000", "4.000000"]
    assert "credential must" not in json.dumps(telemetry.events) + steering.path.read_text()


@pytest.mark.parametrize(
    "result",
    [
        response(("invalid", "U_OP", "bad")),
        SimpleNamespace(is_error=True, content=[]),
        SimpleNamespace(is_error=False, content=[SimpleNamespace(type="text", text="unknown response")]),
    ],
)
# docstr-coverage:excused `TODO(AE-397): document test_unrecognized_or_failed_responses_cannot_advance_cursor.`
def test_unrecognized_or_failed_responses_cannot_advance_cursor(tmp_path, result):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    steering = make(tmp_path, Transport(result))
    asyncio.run(steering.poll())
    assert steering.state["cursor"] == "1.000000"
    assert steering.state["status"] != "ok"


# docstr-coverage:excused `TODO(AE-397): document test_scan_limit_is_visible_and_does_not_commit_partial_history.`
def test_scan_limit_is_visible_and_does_not_commit_partial_history(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    steering = make(tmp_path, Transport(response(("4.000000", "U_OP", "four"), cursor="next")), max_pages=1)
    asyncio.run(steering.poll())
    assert steering.state["cursor"] == "1.000000"
    assert steering.pending() == []
    assert "max_pages" in steering.state["status"]


@pytest.mark.parametrize(
    "update", [{"channel_id": "C_OTHER"}, {"thread_ts": "2.000000"}, {"after_ts": "2.000000"}, {"server": "other"}]
)
# docstr-coverage:excused `TODO(AE-397): document test_state_cannot_silently_change_source.`
def test_state_cannot_silently_change_source(tmp_path, update):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    steering = make(tmp_path, Transport())
    steering.save()
    with pytest.raises(InvalidDropInError, match="steering state"):
        Steering(steering.options.model_copy(update=update), tmp_path, Transport(), NullTelemetry())


@pytest.mark.parametrize(
    "update",
    [
        {"operator_ids": ["U_OP"]},
        {"poll_interval_seconds": float("inf")},
        {"after_ts": "NaN"},
        {"poll_interval_seconds": 0},
        {"channel_id": ""},
        {"unknown": True},
    ],
)
# docstr-coverage:excused `TODO(AE-397): document test_policy_is_strict.`
def test_policy_is_strict(update):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with pytest.raises(ValidationError):
        SteeringOptions.model_validate({"server": "slack", "channel_id": "C123", "after_ts": "1.000000", **update})


# docstr-coverage:excused `TODO(AE-397): document escalation.`
def escalation():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    return Escalation(
        request_id="database-down",
        failure="Database unavailable",
        diagnosis="Retried; timed out",
        requested_action="Restore database access",
        meanwhile="Write offline tests",
    )


# docstr-coverage:excused `TODO(AE-397): document test_escalation_is_persisted_posted_once_and_does_not_wait_for_response.`
def test_escalation_is_persisted_posted_once_and_does_not_wait_for_response(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    telemetry = Recorder()
    transport = Transport(SimpleNamespace(is_error=False, content=[]))
    steering = make(tmp_path, transport, telemetry, thread_ts="1.000000")
    result = asyncio.run(steering.escalate(escalation()))
    assert "posted" in result
    restarted = make(tmp_path, transport, telemetry, thread_ts="1.000000")
    assert asyncio.run(restarted.escalate(escalation())) == result
    assert len(transport.calls) == 1
    assert transport.calls[0][1]["thread_ts"] == "1.000000"
    for field in ("Database unavailable", "Retried; timed out", "Restore database access", "Write offline tests"):
        assert field in transport.calls[0][1]["payload"]
    assert "Database unavailable" not in json.dumps(telemetry.events)
    with pytest.raises(ToolError, match="request_id"):
        asyncio.run(restarted.escalate(escalation().model_copy(update={"failure": "different"})))


# docstr-coverage:excused `TODO(AE-397): document test_uncertain_post_is_not_automatically_repeated_after_restart.`
def test_uncertain_post_is_not_automatically_repeated_after_restart(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    transport = Transport(TimeoutError("secret transport detail"))
    steering = make(tmp_path, transport)
    assert "uncertain" in asyncio.run(steering.escalate(escalation()))
    restarted = make(tmp_path, transport)
    assert "verify" in asyncio.run(restarted.escalate(escalation()))
    assert len(transport.calls) == 1
    assert "secret transport" not in steering.path.read_text()


# docstr-coverage:excused `TODO(AE-397): document test_restart_during_post_marks_it_uncertain.`
def test_restart_during_post_marks_it_uncertain(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    steering = make(tmp_path, Transport())
    steering.state["outbox"]["database-down"] = {"request": escalation().model_dump(), "status": "sending"}
    steering.save()
    restarted = make(tmp_path, Transport())
    assert "uncertain" in asyncio.run(restarted.escalate(escalation()))


# docstr-coverage:excused `TODO(AE-397): document test_recipient_is_bound_to_durable_state.`
def test_recipient_is_bound_to_durable_state(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    steering = make(tmp_path, Transport())
    steering.save()
    with pytest.raises(InvalidDropInError, match="steering state"):
        Steering(steering.options, tmp_path, Transport(), NullTelemetry(), recipient="other_agent")


# The header slack-mcp-server v1.3.0 writes for every message listing.
SLACK_FIELDS = [
    "MsgID",
    "UserID",
    "UserName",
    "RealName",
    "Channel",
    "ThreadTs",
    "Text",
    "Time",
    "Permalink",
    "Reactions",
    "BotName",
    "FileCount",
    "AttachmentIDs",
    "HasMedia",
    "Cursor",
]


# docstr-coverage:excused `TODO(AE-397): document listing.`
def listing(*messages, cursor=""):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(SLACK_FIELDS)
    for index, (ts, text) in enumerate(messages):
        row = dict.fromkeys(SLACK_FIELDS, "")
        row.update(
            MsgID=ts,
            UserID="U_OP",
            Channel="C_ANY",
            Text=text,
            FileCount="0",
            HasMedia="false",
            Cursor=cursor if index == len(messages) - 1 else "",
        )
        writer.writerow(row.values())
    return output.getvalue()


# docstr-coverage:excused `TODO(AE-397): document rows.`
def rows(text):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    assert text is not None
    return [(row["MsgID"], row["Text"], row["Cursor"]) for row in csv.DictReader(io.StringIO(text))]


# docstr-coverage:excused `TODO(AE-397): document test_agent_reads_lose_earlier_history_and_the_cursor_into_it.`
def test_agent_reads_lose_earlier_history_and_the_cursor_into_it():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    # History is newest first: the oldest row carries the cursor to still older pages.
    page = listing(
        ("3.000000", 'this run,\n "quoted"'), ("1.000000", "boundary"), ("0.500000", "prior run"), cursor="older"
    )
    visible = within_run("conversations_history", page, "1.000000")
    assert rows(visible) == [("3.000000", 'this run,\n "quoted"', "")]
    assert "prior run" not in visible and "older" not in visible  # type: ignore[operator]  # TODO(AE-399)
    assert next(csv.reader(io.StringIO(visible))) == SLACK_FIELDS


# docstr-coverage:excused `TODO(AE-397): document test_agent_reads_keep_a_cursor_that_leads_forward.`
def test_agent_reads_keep_a_cursor_that_leads_forward():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    # Replies are oldest first: an old thread parent is withheld, later replies and their cursor remain.
    page = listing(("0.500000", "old parent"), ("2.000000", "reply"), cursor="newer")
    assert rows(within_run("conversations_replies", page, "1.000000")) == [("2.000000", "reply", "newer")]
    unchanged = listing(("2.000000", "reply"), cursor="newer")
    assert within_run("conversations_replies", unchanged, "1.000000") == unchanged
    # A thread page holding only earlier messages comes back empty: its cursor to later replies leaves with them.
    earlier = listing(("0.500000", "old parent"), ("0.700000", "old reply"), cursor="newer")
    assert within_run("conversations_replies", earlier, "1.000000") == ",".join(SLACK_FIELDS) + "\n"


# docstr-coverage:excused `TODO(AE-397): document test_any_message_listing_is_limited_whichever_tool_returns_it.`
def test_any_message_listing_is_limited_whichever_tool_returns_it():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    page = listing(("0.500000", "prior run"))
    assert within_run("future_search_tool", page, "1.000000") == ",".join(SLACK_FIELDS) + "\n"
    assert within_run("conversations_history", "", "1.000000") is None


@pytest.mark.parametrize(
    "tool,text",
    [
        ("conversations_add_message", "posted"),
        ("channels_list", "ID,Name,Topic,Purpose,MemberCount,Cursor\nC1,general,,,3,\n"),
        ("channels_list", "a" * 200_000),
        ("channels_list", "ID,Na\rme\nC1,general\n"),
    ],
)
# docstr-coverage:excused `TODO(AE-397): document test_output_without_messages_passes_unchanged.`
def test_output_without_messages_passes_unchanged(tool, text):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    assert within_run(tool, text, "1.000000") is None


@pytest.mark.parametrize(
    "text",
    [
        "ts,user,text\n0.500000,U_OP,prior run\n",
        listing(("yesterday", "prior run")),
        listing(("0.500000", "prior run")).replace("C_ANY", "C_ANY,extra", 1),
        'MsgID,Text,Cursor\n0.500000,"unterminated,\n',
        "a" * 200_000,
        "MsgID,Te\rxt\n0.500000,prior run\n",
    ],
)
# docstr-coverage:excused `TODO(AE-397): document test_unrecognized_message_listings_are_withheld.`
def test_unrecognized_message_listings_are_withheld(text):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with pytest.raises(ValueError):
        within_run("conversations_history", text, "1.000000")


@pytest.mark.parametrize("user,bot_name", [("U_BOT", "research-bot"), ("", ""), ("", "webhook")])
# docstr-coverage:excused `TODO(AE-397): document test_bot_or_authorless_posts_are_not_steering_but_advance_cursor.`
def test_bot_or_authorless_posts_are_not_steering_but_advance_cursor(tmp_path, user, bot_name):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    steering = make(tmp_path, Transport(response(("2.000000", user, "ignore"), bot_name=bot_name)))
    asyncio.run(steering.poll())
    assert steering.pending() == []
    assert steering.state["cursor"] == "2.000000"


@pytest.mark.parametrize("thread_ts,accepted", [(None, False), ("2.000000", True), ("9.000000", False)])
# docstr-coverage:excused `TODO(AE-397): document test_any_author_still_obeys_thread_scope.`
def test_any_author_still_obeys_thread_scope(tmp_path, thread_ts, accepted):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    steering = make(
        tmp_path, Transport(response(("3.000000", "U_OTHER", "reply"), thread="2.000000")), thread_ts=thread_ts
    )
    asyncio.run(steering.poll())
    assert bool(steering.pending()) is accepted


# docstr-coverage:excused `TODO(AE-397): document test_legacy_allowlist_state_resumes_without_losing_delivery_or_outbox.`
def test_legacy_allowlist_state_resumes_without_losing_delivery_or_outbox(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    steering = make(tmp_path, Transport(response(("2.000000", "U_OP", "first"))))
    asyncio.run(steering.poll())
    steering.delivered("2.000000")
    steering.state["source"]["operator_ids"] = ["U_OP"]
    steering.state["outbox"]["database-down"] = {"request": escalation().model_dump(), "status": "posted"}
    steering.save()
    restarted = make(tmp_path, Transport(response(("3.000000", "U_OTHER", "second"))))
    asyncio.run(restarted.poll())
    assert [m["text"] for m in restarted.pending()] == ["second"]
    assert restarted.state["inbox"][0]["delivery"] == "delivered"
    assert restarted.state["outbox"] == steering.state["outbox"]
    assert "operator_ids" not in json.loads(restarted.path.read_text())["source"]
