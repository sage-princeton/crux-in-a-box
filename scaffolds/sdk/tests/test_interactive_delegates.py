"""Exercise the real SDK loop with deterministic delegate models and persistent sessions."""

import asyncio
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from crux_scaffold.delegate_mailboxes import DelegateMailboxes
from crux_scaffold.delegate_message import DelegateMessage
from crux_scaffold.delegate_tasks import DelegateTasks
from crux_scaffold.openai_agents_sdk.openai_agents_runtime import OpenAIAgentsRuntime
from crux_scaffold.scaffold import Scaffold

from drop_ins import edit
from scripted import ScriptedModel, call, say


def mailboxes(runtime: OpenAIAgentsRuntime) -> DelegateMailboxes:
    """Open a separate reader as a native mailbox client would.

    :param runtime: The run whose durable state is inspected.
    :returns: Persistent delegate store.
    """
    return DelegateMailboxes(runtime.context.state_dir / "delegates.sqlite")


async def wait_finished(runtime: OpenAIAgentsRuntime, task_id: str) -> None:
    """Wait for a terminal state without collecting a result.

    :param runtime: Active run.
    :param task_id: Assignment to observe.
    """
    boxes = mailboxes(runtime)
    async with asyncio.timeout(2):
        while boxes.get(task_id).status == "running":
            await asyncio.sleep(0.001)


# docstr-coverage:excused `TODO(AE-397): document interactive.`
def interactive(root):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(root, "scaffold.toml", 'delegates = ["engineer", "reviewer"]', 'delegates = ["reviewer"]')
    with (root / "scaffold.toml").open("a") as config:
        config.write("\n[runtime]\ninteractive_delegates = true\n")


# docstr-coverage:excused `TODO(AE-397): document tool.`
def tool(runtime, agent, name):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    return next(t for t in runtime.inventory.agents[agent].tools if t.name == name)


# docstr-coverage:excused `TODO(AE-397): document invoke.`
async def invoke(runtime, name, **args):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    return json.loads(await tool(runtime, "pm", name).on_invoke_tool(None, json.dumps(args)))


# docstr-coverage:excused `TODO(AE-397): document test_assistant_questions_progress_steering_and_same_session_resume.`
def test_assistant_questions_progress_steering_and_same_session_resume(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    interactive(drop_in_dir)
    researcher = ScriptedModel(
        call("ask_pi", {"message": "Which dataset?"}, "q"),
        call("report_progress", {"message": "Read the methods"}, "p"),
        say("initial result"),
        say("revised result"),
    )
    scaffold = assemble(drop_in_dir, {"reviewer": researcher})

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            started = await invoke(scaffold.runtime, "reviewer", brief="Compare methods")
            public_task_fields = {"id", "name", "status", "started_at", "updated_at", "collected", "result"}
            assert set(started) == public_task_fields
            task_id = started["id"]
            await wait_finished(scaffold.runtime, task_id)
            mailboxes(scaffold.runtime).save_native_thread(task_id, "private-native-id")
            mailboxes(scaffold.runtime).save_native_usage(task_id, {"input_tokens": 123})
            assert not any(
                t.name in {"send_message", "interrupt_delegate", "request_progress"}
                for t in scaffold.runtime.inventory.agents["reviewer"].tools
            )
            inbox = await invoke(scaffold.runtime, "delegate_inbox", wait_seconds=0)
            assert set(inbox["results"][0]) == public_task_fields
            assert set(inbox["tasks"][0]) == public_task_fields - {"result"} | {"questions", "progress"}
            question = inbox["tasks"][0]["questions"][0]
            assert question["text"] == "Which dataset?"
            assert inbox["messages"][0] == question
            receipt = await invoke(
                scaffold.runtime,
                "send_message",
                task_id=task_id,
                message="Use dataset B",
                reply_to=question["id"],
                interrupt=False,
            )
            assert set(receipt) == set(DelegateMessage.model_fields)
            assert receipt["text"] == "Use dataset B" and receipt["reply_to"] == question["id"]
            await wait_finished(scaffold.runtime, task_id)
            result = (await invoke(scaffold.runtime, "delegate_inbox", wait_seconds=1))["results"][0]
            assert result["result"] == "revised result"
            assert result["id"] == task_id
            context = json.dumps(researcher.inputs[-1])
            assert "Compare methods" in context and "initial result" in context and "Use dataset B" in context
            assert scaffold.context.usage.by_source["reviewer"].requests == 4

    asyncio.run(run())


# docstr-coverage:excused `TODO(AE-397): document test_interrupt_progress_and_restart_preserve_identity.`
def test_interrupt_progress_and_restart_preserve_identity(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    interactive(drop_in_dir)
    researcher = ScriptedModel(say("resumed"))
    scaffold = assemble(drop_in_dir, {"reviewer": researcher})

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        active = asyncio.Event()
        original = researcher.get_response

        # docstr-coverage:excused `TODO(AE-397): document blocked.`
        async def blocked(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            active.set()
            await asyncio.Future()

        researcher.get_response = blocked  # type: ignore[method-assign]  # TODO(AE-399)
        async with scaffold.resources():
            task = await invoke(scaffold.runtime, "reviewer", brief="Keep this brief")
            await active.wait()
            requested = await invoke(scaffold.runtime, "request_progress", task_id=task["id"])
            assert requested["kind"] == "request_progress"
            stopped = await invoke(scaffold.runtime, "interrupt_delegate", task_id=task["id"])
            assert stopped["status"] == "interrupted"
        researcher.get_response = original  # type: ignore[method-assign]  # TODO(AE-399)
        restarted = assemble(drop_in_dir, {"reviewer": researcher})
        async with restarted.resources():
            await invoke(
                restarted.runtime,
                "send_message",
                task_id=task["id"],
                message="Continue with tests",
                reply_to=None,
                interrupt=False,
            )
            result = (await invoke(restarted.runtime, "delegate_inbox", wait_seconds=1))["results"][0]
            assert result["id"] == task["id"] and result["result"] == "resumed"
            assert "Keep this brief" in json.dumps(researcher.inputs[-1])
            assert "report_progress" in json.dumps(researcher.inputs[-1])

    asyncio.run(run())


# docstr-coverage:excused `TODO(AE-397): document test_upward_mail_cannot_preempt_pi_and_inbox_returns_for_question.`
def test_upward_mail_cannot_preempt_pi_and_inbox_returns_for_question(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    interactive(drop_in_dir)
    pm = ScriptedModel(say("done"))
    reviewer = ScriptedModel()
    scaffold = assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer})

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            entered, release = asyncio.Event(), asyncio.Event()
            original = pm.get_response

            # docstr-coverage:excused `TODO(AE-397): document model.`
            async def model(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
                entered.set()
                await release.wait()
                return await original(*args, **kwargs)

            pm.get_response = model  # type: ignore[method-assign]  # TODO(AE-399)

            # docstr-coverage:excused `TODO(AE-397): document delegate.`
            async def delegate(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
                await asyncio.Future()

            reviewer.get_response = delegate  # type: ignore[method-assign]  # TODO(AE-399)
            task = await invoke(scaffold.runtime, "reviewer", brief="Investigate")
            pi_turn = asyncio.create_task(scaffold.workflow.run("Do work", workflow="test"))
            await entered.wait()
            mailboxes(scaffold.runtime).delegate(task["id"]).ask_pi("Which control?")
            await asyncio.sleep(0.02)
            assert not pi_turn.done() and pm.inputs == []
            result = await asyncio.wait_for(invoke(scaffold.runtime, "delegate_inbox", wait_seconds=10), 0.5)
            assert result["messages"][0]["text"] == "Which control?"
            assert result["results"] == []
            assert not result["tasks"][0]["collected"]
            release.set()
            outcome = await pi_turn
            assert not outcome.completed and "outstanding" in outcome.final_output
            assert len(pm.inputs) == 1

    asyncio.run(run())


# docstr-coverage:excused `TODO(AE-397): document test_pending_pi_message_is_in_every_active_delegate_call.`
def test_pending_pi_message_is_in_every_active_delegate_call(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    interactive(drop_in_dir)
    researcher = ScriptedModel(call("read_file", {"path": "AGENTS.md"}, "read"), say("done"))
    scaffold = assemble(drop_in_dir, {"reviewer": researcher})

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            task = await invoke(scaffold.runtime, "reviewer", brief="Inspect")
            await invoke(
                scaffold.runtime,
                "send_message",
                task_id=task["id"],
                message="Prioritize evidence",
                reply_to=None,
                interrupt=False,
            )
            await wait_finished(scaffold.runtime, task["id"])
            assert len(researcher.inputs) == 2
            assert all(json.dumps(items).count("Prioritize evidence") == 1 for items in researcher.inputs)
            assert json.dumps(researcher.inputs[-1]).index("Prioritize evidence") < json.dumps(
                researcher.inputs[-1]
            ).index("PM standing context")
            assert not mailboxes(scaffold.runtime).pending("delegate", task["id"])

    asyncio.run(run())


# docstr-coverage:excused `TODO(AE-397): document test_mail_arriving_during_final_response_gets_a_followup_turn.`
def test_mail_arriving_during_final_response_gets_a_followup_turn(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    interactive(drop_in_dir)
    researcher = ScriptedModel(say("old result"), say("updated result"))
    scaffold = assemble(drop_in_dir, {"reviewer": researcher})

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            original = researcher.get_response

            # docstr-coverage:excused `TODO(AE-397): document respond.`
            async def respond(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
                result = await original(*args, **kwargs)
                if len(researcher.inputs) == 1:
                    task = mailboxes(scaffold.runtime).latest("reviewer")
                    assert task is not None
                    await invoke(
                        scaffold.runtime,
                        "send_message",
                        task_id=task.id,
                        message="Review the new evidence",
                        reply_to=None,
                        interrupt=False,
                    )
                return result

            researcher.get_response = respond  # type: ignore[method-assign]  # TODO(AE-399)
            task = await invoke(scaffold.runtime, "reviewer", brief="Analyze")
            await wait_finished(scaffold.runtime, task["id"])
            result = (await invoke(scaffold.runtime, "delegate_inbox", wait_seconds=0))["results"][0]
            assert result["result"] == "updated result"
            assert "Review the new evidence" in json.dumps(researcher.inputs[-1])

    asyncio.run(run())


# docstr-coverage:excused `TODO(AE-397): document test_coding_interrupt_before_start_retains_the_original_brief.`
def test_coding_interrupt_before_start_retains_the_original_brief(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    interactive(drop_in_dir)
    edit(drop_in_dir, "scaffold.toml", 'delegates = ["reviewer"]', 'delegates = ["engineer"]')
    scaffold = assemble(drop_in_dir)

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            task = await invoke(scaffold.runtime, "engineer", brief="ORIGINAL assignment")
            await invoke(scaffold.runtime, "interrupt_delegate", task_id=task["id"])
            assert not scaffold.coding_agents["engineer"].briefs
            await invoke(
                scaffold.runtime,
                "send_message",
                task_id=task["id"],
                message="Proceed now",
                reply_to=None,
                interrupt=False,
            )
            await asyncio.wait_for(wait_finished(scaffold.runtime, task["id"]), 1)
            assert "ORIGINAL assignment" in scaffold.coding_agents["engineer"].briefs[0]

    asyncio.run(run())


@pytest.mark.parametrize("event", ["progress", "completed", "failed"])
# docstr-coverage:excused `TODO(AE-397): document test_pi_handles_another_delegate_event_before_slow_worker_finishes.`
def test_pi_handles_another_delegate_event_before_slow_worker_finishes(drop_in_dir, assemble, event):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    interactive(drop_in_dir)
    edit(drop_in_dir, "scaffold.toml", 'delegates = ["reviewer"]', 'delegates = ["engineer", "reviewer"]')
    pm = ScriptedModel(
        [
            call("engineer", {"brief": "Long experiment"}, "slow"),
            call("reviewer", {"brief": "Independent analysis"}, "fast"),
        ],
        call("delegate_inbox", {"wait_seconds": 120}, "wait"),
    )
    reviewer = ScriptedModel(say("analysis finished"))
    scaffold = assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer})

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            release = asyncio.Event()
            original_pi, original_review = pm.get_response, reviewer.get_response

            # docstr-coverage:excused `TODO(AE-397): document slow.`
            async def slow(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
                await asyncio.Future()

            # docstr-coverage:excused `TODO(AE-397): document review.`
            async def review(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
                await release.wait()
                if event == "failed":
                    raise RuntimeError("analysis failed")
                if event == "progress":
                    task = mailboxes(scaffold.runtime).latest("reviewer")
                    assert task is not None
                    mailboxes(scaffold.runtime).delegate(task.id).report_progress("Important update")
                    await asyncio.Future()
                return await original_review(*args, **kwargs)

            # docstr-coverage:excused `TODO(AE-397): document pi.`
            async def pi(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
                if len(pm.inputs) == 1:
                    asyncio.get_running_loop().call_later(0.02, release.set)
                elif len(pm.inputs) == 2:
                    inputs = kwargs.get("input", args[1] if len(args) > 1 else None)
                    assert (
                        "Important update"
                        if event == "progress"
                        else "analysis " + ("finished" if event == "completed" else "failed")
                    ) in json.dumps(inputs)
                    slow_task = mailboxes(scaffold.runtime).latest("engineer")
                    assert slow_task is not None
                    assert slow_task.status == "running"
                    stops = [call("interrupt_delegate", {"task_id": slow_task.id}, "stop-slow")]
                    if event == "progress":
                        fast = mailboxes(scaffold.runtime).latest("reviewer")
                        assert fast is not None
                        stops.append(call("interrupt_delegate", {"task_id": fast.id}, "stop-fast"))
                    pm.turns.extend([stops, call("delegate_inbox", {"wait_seconds": 0}, "collect"), say("handled")])
                return await original_pi(*args, **kwargs)

            scaffold.coding_agents["engineer"].execute = slow
            reviewer.get_response, pm.get_response = review, pi  # type: ignore[method-assign]  # TODO(AE-399)
            names = {t.name for t in scaffold.runtime.inventory.agents["pm"].tools}
            assert "delegate_inbox" in names
            assert not {"engineer_result", "reviewer_result"} & names
            outcome = await asyncio.wait_for(scaffold.workflow.run("Coordinate", workflow="test"), 3)
            assert outcome.completed and outcome.final_output == "handled"
            assert all(t["collected"] for t in scaffold.runtime.delegates.status())
            assert not mailboxes(scaffold.runtime).pending("pi")
            history = json.dumps(await scaffold.runtime.session.get_items())
            assert "Important update" in history if event == "progress" else "analysis " in history
            instructions = pm.instructions[0]
            assert "delegate_inbox(wait_seconds=0)" in instructions and "_result(wait=" not in instructions

    asyncio.run(run())


@pytest.mark.parametrize(("limit", "expected"), [("0.25", 0.25), ("1800", 1800), ('"unlimited"', 3600)])
# docstr-coverage:excused `TODO(AE-397): document test_inbox_wait_uses_the_configured_bound.`
def test_inbox_wait_uses_the_configured_bound(drop_in_dir, assemble, limit, expected, monkeypatch):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    interactive(drop_in_dir)
    edit(
        drop_in_dir,
        "scaffold.toml",
        "interactive_delegates = true",
        f"interactive_delegates = true\ncoding_result_wait_seconds = {limit}",
    )
    scaffold = assemble(drop_in_dir)

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            # docstr-coverage:excused `TODO(AE-397): document inbox.`
            async def inbox(_self, seconds):  # type: ignore[no-untyped-def]  # TODO(AE-398)
                assert seconds == expected
                return {"tasks": [], "messages": [], "results": []}

            monkeypatch.setattr(DelegateTasks, "inbox", inbox)
            assert (await invoke(scaffold.runtime, "delegate_inbox", wait_seconds=3600))["results"] == []

    asyncio.run(run())


def test_delegate_report_needs_an_active_assignment(drop_in_dir: Path, assemble: Callable[..., Scaffold]) -> None:
    """An unassigned SDK participant cannot send mail into another conversation.

    :param drop_in_dir: Temporary run configuration.
    :param assemble: Scaffold constructor using scripted models.
    """
    interactive(drop_in_dir)
    runtime = assemble(drop_in_dir).runtime
    runtime.build()
    question = tool(runtime, "reviewer", "ask_pi")
    result = asyncio.run(question.on_invoke_tool(None, '{"message":"Whose task?"}'))
    assert json.loads(result) == {"error": "No active delegate conversation"}


def test_concurrent_questions_reach_only_their_own_assignment(
    drop_in_dir: Path, assemble: Callable[..., Scaffold]
) -> None:
    """Run two custom agents concurrently and correlate their questions by task ID.

    :param drop_in_dir: Temporary configuration.
    :param assemble: Scaffold constructor with scripted models.
    """
    interactive(drop_in_dir)
    edit(drop_in_dir, "scaffold.toml", 'delegates = ["reviewer"]', 'delegates = ["reviewer", "editor"]')
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write(
            '\n[agents.editor]\npersona="personas/reviewer.md"\ndescription="Edit text"\n[agents.observer]\npersona="personas/reviewer.md"\n'
        )
    names = ("reviewer", "editor")
    models = {name: ScriptedModel(call("ask_pi", {"message": name}, name), say("finished")) for name in names}
    scaffold = assemble(drop_in_dir, models)

    async def run() -> None:
        """Dispatch both tasks before yielding to either model."""
        async with scaffold.resources():
            assert not scaffold.runtime.inventory.agents["observer"].tools
            first, second = await asyncio.gather(*(invoke(scaffold.runtime, name, brief=name) for name in names))
            await asyncio.gather(*(wait_finished(scaffold.runtime, task["id"]) for task in (first, second)))
            result = await invoke(scaffold.runtime, "delegate_inbox", wait_seconds=0)
            assert {m["task_id"]: m["text"] for m in result["messages"]} == {
                first["id"]: "reviewer",
                second["id"]: "editor",
            }

    asyncio.run(run())


def test_shutdown_attempts_every_cleanup_after_delegate_close_fails(
    drop_in_dir: Path, assemble: Callable[..., Scaffold], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that a failed delegate shutdown still releases coding tasks and connections.

    :param drop_in_dir: Configured run input.
    :param assemble: Scaffold factory.
    :param monkeypatch: Replace close operations with observable callbacks.
    """
    interactive(drop_in_dir)
    scaffold = assemble(drop_in_dir, {"pm": ScriptedModel(say("done"))})
    stopped = []

    async def fail_close() -> None:
        """Record the delegate cleanup and surface its failure.

        :raises RuntimeError: Simulates a failed delegate cleanup.
        """
        stopped.append("delegates")
        raise RuntimeError("delegate shutdown")

    async def cancel_coding() -> None:
        """Record cancellation of pending coding work."""
        stopped.append("coding")

    async def close_connections() -> None:
        """Record transport cleanup after all task owners have stopped."""
        stopped.append("connections")

    assert scaffold.runtime.delegates is not None
    monkeypatch.setattr(scaffold.runtime.delegates, "close", fail_close)
    monkeypatch.setattr(scaffold.runtime._coding_tasks, "cancel", cancel_coding)
    monkeypatch.setattr(scaffold.runtime.inventory.connections, "close", close_connections)

    with pytest.raises(RuntimeError, match="delegate shutdown"):
        asyncio.run(scaffold.run())

    assert stopped == ["delegates", "coding", "connections"]
    assert scaffold.store.load().usage.started_at is not None


def test_abandoned_pi_turn_stops_delegates_before_the_run_scope_closes(
    drop_in_dir: Path, assemble: Callable[..., Scaffold]
) -> None:
    """A loop that cancels a PI turn, as the TabPFN reserve does, can finalize without that turn's delegates.

    :param drop_in_dir: Temporary configuration.
    :param assemble: Scaffold constructor with scripted models.
    """
    interactive(drop_in_dir)
    pm, reviewer = ScriptedModel(), ScriptedModel()
    scaffold = assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer})

    async def run() -> str:
        """Cancel a PI turn while its delegate is active and read the delegate's state inside the scope.

        :returns: Persisted delegate status after the turn is abandoned.
        """
        async with scaffold.resources():
            entered = asyncio.Event()

            async def blocked(*args: object, **kwargs: object) -> None:
                """Hold a model call open until cancelled.

                :param *args: Ignored model request.
                :param **kwargs: Ignored model request options.
                """
                entered.set()
                await asyncio.Future()

            reviewer.get_response = pm.get_response = blocked  # type: ignore[method-assign]
            task = await invoke(scaffold.runtime, "reviewer", brief="Long experiment")
            pi_turn = asyncio.create_task(scaffold.workflow.run("Research", workflow="research"))
            await entered.wait()
            pi_turn.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pi_turn
            return mailboxes(scaffold.runtime).get(task["id"]).status

    assert asyncio.run(run()) == "interrupted"
