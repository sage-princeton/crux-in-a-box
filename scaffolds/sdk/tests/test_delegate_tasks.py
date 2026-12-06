"""Inbox waits observe all delegates without owning or cancelling their work."""

import asyncio
from contextlib import nullcontext
from pathlib import Path

import pytest

from crux_scaffold.conversation import Conversation
from crux_scaffold.delegate_mailboxes import DelegateMailboxes
from crux_scaffold.delegate_message import DelegateMessage
from crux_scaffold.delegate_task_record import DelegateTaskRecord
from crux_scaffold.delegate_tasks import DelegateTasks
from crux_scaffold.telemetry import NullTelemetry


@pytest.mark.parametrize("event", ["progress", "question", "completed", "failed", "interrupted"])
# docstr-coverage:excused `TODO(AE-397): document test_inbox_wakes_for_any_delegate_while_another_remains_running.`
def test_inbox_wakes_for_any_delegate_while_another_remains_running(tmp_path, event):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        release = asyncio.Event()

        # docstr-coverage:excused `TODO(AE-397): document execute.`
        async def execute(task, conversation):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            if task.name == "slow":
                await asyncio.Future()
            await release.wait()
            if event == "failed":
                raise RuntimeError("experiment failed")
            return "experiment complete"

        boxes = DelegateMailboxes(tmp_path / "delegates.sqlite")
        tasks = DelegateTasks(boxes, execute, NullTelemetry(), nullcontext)
        slow = tasks.start("slow", "Long experiment")
        other = tasks.start("other", "Independent work")
        try:
            waiting = asyncio.create_task(tasks.inbox(wait_seconds=10))
            await asyncio.sleep(0.02)
            assert not waiting.done()
            if event in {"progress", "question"}:
                # A separate connection represents mail from a Codex MCP subprocess.
                mailbox = DelegateMailboxes(boxes.path).delegate(other["id"])
                message = (
                    mailbox.ask_pi("Which control?")
                    if event == "question"
                    else mailbox.report_progress("Found a blocker")
                )
            elif event == "interrupted":
                await tasks.stop(other["id"])
            else:
                release.set()
            inbox = await asyncio.wait_for(waiting, 1)
            assert not tasks.tasks[slow["id"]].done()
            assert not boxes.get(slow["id"]).collected
            if event in {"progress", "question"}:
                assert inbox["messages"] == [message]
                assert inbox["results"] == []
            else:
                assert len(inbox["results"]) == 1
                result = inbox["results"][0]
                assert result["id"] == other["id"] and result["status"] == event and result["collected"]
                assert result["result"]
                assert "brief" not in result and "usage" not in result
                assert boxes.get(other["id"]).result == result["result"]
                # A result that was already collected must not release every later wait.
                again = asyncio.create_task(tasks.inbox(wait_seconds=10))
                await asyncio.sleep(0.02)
                assert not again.done()
                again.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await again
        finally:
            await tasks.close()

    asyncio.run(run())


# docstr-coverage:excused `TODO(AE-397): document test_inbox_collects_all_ready_results_and_resumed_tasks_can_finish_again.`
def test_inbox_collects_all_ready_results_and_resumed_tasks_can_finish_again(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        # docstr-coverage:excused `TODO(AE-397): document execute.`
        async def execute(task, conversation):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            messages = tasks.mailboxes.pending("delegate", task.id)
            tasks.mailboxes.delivered([m.id for m in messages])
            return conversation.prompt

        tasks = DelegateTasks(DelegateMailboxes(tmp_path / "delegates.sqlite"), execute, NullTelemetry(), nullcontext)
        first = tasks.start("first", "First result")
        second = tasks.start("second", "Second result")
        await asyncio.gather(*tasks.tasks.values())
        inbox = await tasks.inbox()
        assert {r["result"] for r in inbox["results"]} == {"First result", "Second result"}
        assert all(t["collected"] for t in inbox["tasks"])
        assert (await tasks.inbox())["results"] == []
        receipt = await tasks.send(first["id"], "Revise", reply_to=None, interrupt=False)
        assert isinstance(receipt, DelegateMessage)
        assert receipt.task_id == first["id"] and receipt.text == "Revise"
        await tasks.tasks[first["id"]]
        resumed = (await tasks.inbox())["results"]
        assert len(resumed) == 1 and resumed[0]["id"] == first["id"]
        assert tasks.mailboxes.get(second["id"]).result == "Second result"

    asyncio.run(run())


# docstr-coverage:excused `TODO(AE-397): document test_inbox_timeout_and_cancellation_leave_delegates_running.`
def test_inbox_timeout_and_cancellation_leave_delegates_running(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        # docstr-coverage:excused `TODO(AE-397): document execute.`
        async def execute(task, conversation):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            await asyncio.Future()

        tasks = DelegateTasks(DelegateMailboxes(tmp_path / "delegates.sqlite"), execute, NullTelemetry(), nullcontext)
        task = tasks.start("worker", "Continue independently")
        try:
            receipt = tasks.request_progress(task["id"])
            assert isinstance(receipt, DelegateMessage)
            assert receipt.task_id == task["id"] and receipt.kind == "request_progress"
            for wait_seconds in [0, 0.02]:
                inbox = await asyncio.wait_for(tasks.inbox(wait_seconds), 1)
                assert inbox["messages"] == inbox["results"] == []
                assert inbox["tasks"][0]["status"] == "running"
            waiting = asyncio.create_task(tasks.inbox(10))
            await asyncio.sleep(0.02)
            waiting.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiting
            assert not tasks.tasks[task["id"]].done()
            assert not tasks.mailboxes.get(task["id"]).collected
        finally:
            await tasks.close()
        ended = tasks.request_progress(task["id"])
        assert isinstance(ended, dict)
        assert ended["status"] == "interrupted"
        assert set(ended) == {"id", "name", "status", "started_at", "updated_at", "collected", "result"}

    asyncio.run(run())


# docstr-coverage:excused `TODO(AE-397): document test_idle_and_restart_recovery_return_without_waiting.`
def test_idle_and_restart_recovery_return_without_waiting(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        # docstr-coverage:excused `TODO(AE-397): document execute.`
        async def execute(task, conversation):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            raise AssertionError("Recovery must not start a delegate")

        boxes = DelegateMailboxes(tmp_path / "delegates.sqlite")
        tasks = DelegateTasks(boxes, execute, NullTelemetry(), nullcontext)
        assert await asyncio.wait_for(tasks.inbox(10), 0.5) == {"tasks": [], "messages": [], "results": []}
        task = boxes.start("worker", "Original brief")
        tasks.recover()
        result = (await asyncio.wait_for(tasks.inbox(10), 0.5))["results"][0]
        assert result["id"] == task.id and result["status"] == "interrupted"
        assert result["collected"]

    asyncio.run(run())


def test_outstanding_includes_finished_work_until_collected(tmp_path: Path) -> None:
    """Expose work to the gate decision until its terminal report is collected.

    :param tmp_path: Directory for the delegate database.
    """

    async def execute(task: DelegateTaskRecord, conversation: Conversation) -> str:
        """Return the admitted brief.

        :param task: Assigned delegate task.
        :param conversation: Invocation with the same identity.
        :returns: Assignment text.
        """
        assert task.id == conversation.id
        return task.brief

    async def run() -> None:
        """Check the observable status before execution, after completion and after collection."""
        boxes = DelegateMailboxes(tmp_path / "delegates.sqlite")
        tasks = DelegateTasks(boxes, execute, NullTelemetry(), nullcontext)
        receipt = tasks.start("worker", "Measure")
        assert [task["status"] for task in tasks.outstanding()] == ["running"]
        await tasks.tasks[receipt["id"]]
        assert [task["status"] for task in tasks.outstanding()] == ["completed"]
        await tasks.inbox()
        assert tasks.outstanding() == []

    asyncio.run(run())
