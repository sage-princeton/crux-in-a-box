"""Async delegate lifecycle, independent of the SDK that executes a conversation."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager

from crux_scaffold.conversation import Conversation
from crux_scaffold.delegate_mailboxes import DelegateMailboxes
from crux_scaffold.delegate_message import DelegateMessage
from crux_scaffold.delegate_task_record import DelegateTaskRecord
from crux_scaffold.telemetry import Telemetry

# TODO(AE-330): Document all classes and methods with reStructuredText, including raised exceptions.


class DelegateTasks:
    """Own running tasks; the mailbox store owns durable identity, results and messages."""

    # docstr-coverage:excused `TODO(AE-330): document __init__.`
    def __init__(  # noqa: DOC101, DOC103  # TODO(AE-330)
        self,
        mailboxes: DelegateMailboxes,
        execute: Callable[[DelegateTaskRecord, Conversation], Awaitable[str]],
        telemetry: Telemetry,
        execution_slot: Callable[[], AbstractAsyncContextManager[None]],
    ) -> None:
        self.mailboxes, self.execute, self.telemetry = mailboxes, execute, telemetry
        self._execution_slot = execution_slot
        self.tasks: dict[str, asyncio.Task] = {}

    def start(self, name: str, brief: str) -> dict:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-330)
        """Start a new brief without blocking its caller."""
        task = self.mailboxes.start(name, brief)
        self._launch(task, brief)
        return self._view(task)

    @staticmethod
    def _view(task: DelegateTaskRecord) -> dict:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-330)
        """Expose work state without leaking conversation-storage or accounting internals into tool responses."""
        keys = ("id", "name", "status", "started_at", "updated_at", "collected", "result")
        return task.model_dump(mode="json", include=set(keys))

    # docstr-coverage:excused `TODO(AE-330): document _launch.`
    def _launch(self, task: DelegateTaskRecord, prompt: str, *, resuming: bool = False) -> None:
        # docstr-coverage:excused `TODO(AE-330): document run.`
        async def run():  # type: ignore[no-untyped-def]  # TODO(AE-393)
            try:
                mailbox = self.mailboxes.delegate(task.id)
                conversation = Conversation(task.id, prompt, mailbox, resuming)
                while True:
                    async with self._execution_slot():
                        result = await self.execute(task, conversation)
                    if not self.mailboxes.pending("delegate", task.id):
                        break
                    # Mail arriving during the last model call still belongs to this conversation.
                    conversation = Conversation(
                        task.id, "Continue using the PI messages that arrived as your last turn ended.", mailbox, True
                    )
            except asyncio.CancelledError:
                self.mailboxes.finish(task.id, "interrupted", "Interrupted; partial work may exist.")
                raise
            except Exception as exc:  # noqa: BLE001 - Delegate failure is a result the PI can act on.
                self.mailboxes.finish(task.id, "failed", str(exc))
            else:
                self.mailboxes.finish(task.id, "completed", result)
            finally:
                self.flush_events()

        self.mailboxes.resume(task.id)
        self.tasks[task.id] = asyncio.create_task(run())
        self.flush_events()

    # docstr-coverage:excused `TODO(AE-330): document _current.`
    def _current(self, task_id: str) -> DelegateTaskRecord:
        task = self.mailboxes.get(task_id)
        latest = self.mailboxes.latest(task.name)
        if latest is None or latest.id != task_id:
            raise ValueError("This task has been superseded by a new brief")
        return task

    async def stop(self, task_id: str) -> dict:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-330)
        """Wait for delegate cancellation/cleanup before reporting interruption."""
        self._current(task_id)
        task = self.tasks.get(task_id)
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            # A task cancelled before its coroutine started cannot run its finally block.
            if self.mailboxes.get(task_id).status == "running":
                self.mailboxes.finish(task_id, "interrupted", "Interrupted before execution.")
        self.flush_events()
        return self._view(self.mailboxes.get(task_id))

    async def send(self, task_id: str, message: str, *, reply_to: str | None, interrupt: bool) -> DelegateMessage:
        """Queue steering and resume ended work in the same conversation.

        :param task_id: Current delegate task receiving the message.
        :param message: Steering or reply text to persist.
        :param reply_to: Optional question ID from the same task.
        :param interrupt: Whether to stop active work before resuming it.
        :returns: Typed message receipt for serialization by the tool adapter.
        """
        task = self._current(task_id)
        receipt = self.mailboxes.send(task_id, message, reply_to=reply_to)
        if interrupt:
            await self.stop(task_id)
        active = self.tasks.get(task_id)
        if not active or active.done():
            self._launch(task, "Continue the assigned brief using the new PI messages.", resuming=True)
        self.flush_events()
        return receipt

    def request_progress(self, task_id: str) -> DelegateMessage | dict:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-330)
        """Solicit a fresh report from active work; ended work returns its final state without restarting it."""
        task = self._current(task_id)
        if task.status != "running":
            return self._view(task)
        receipt = self.mailboxes.send(
            task_id,
            "Report your latest progress using report_progress: work completed, "
            "evidence/artifacts, blockers, and next step. Then continue the task.",
            kind="request_progress",
        )
        self.flush_events()
        return receipt

    async def inbox(self, wait_seconds: float = 0) -> dict:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-330)
        """Wait for any mail or terminal task, then collect every ready result without stopping other work."""
        deadline = asyncio.get_running_loop().time() + wait_seconds
        while True:
            tasks = self.mailboxes.summary()
            messages = self.mailboxes.pending("pi")
            ready = [task for task in tasks if task.status != "running" and not task.collected]
            remaining = deadline - asyncio.get_running_loop().time()
            if messages or ready or remaining <= 0 or not any(task.status == "running" for task in tasks):
                break
            await asyncio.sleep(min(0.1, remaining))
        results = [self._view(claimed) for task in ready if (claimed := self.mailboxes.collect(task.id)) is not None]
        self.flush_events()
        return {
            "tasks": self.status(),
            "messages": messages,
            "results": results,
        }

    def status(self) -> list[dict]:  # noqa: DOC201  # TODO(AE-330)
        """Small durable context: identity, lifecycle, progress and unanswered questions, not entire briefs."""
        keys = ("id", "name", "status", "started_at", "updated_at", "collected", "progress", "questions")
        return [task.model_dump(mode="json", include=set(keys)) for task in self.mailboxes.summary()]

    def outstanding(self) -> list[dict]:
        """List assignments that still prevent the phase from advancing.

        :returns: Status views including terminal results awaiting collection.
        """
        return [task for task in self.status() if not task["collected"]]

    def recover(self) -> None:
        """Mark abandoned work interrupted without automatically rescheduling it."""
        self.mailboxes.interrupt_running()
        self.flush_events()

    async def close(self) -> None:
        """Stop all active delegates before shutting down their transports."""
        await asyncio.gather(*(self.stop(key) for key, task in self.tasks.items() if not task.done()))
        self.flush_events()

    def flush_events(self) -> None:
        """Export durable events written by either the runtime or a worker's MCP subprocess."""
        events = self.mailboxes.events()
        for event in events:
            self.telemetry.record(f"delegate:{event.kind}", "span", None, event.model_dump(mode="json"))
        self.mailboxes.traced([event.id for event in events])
