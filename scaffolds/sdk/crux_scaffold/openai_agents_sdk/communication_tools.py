"""Bind task and mailbox tools necessary for agent coordination.

Omitted from the tools/ directory because these tools are automatically generated and bound based on the
scaffold-configured delegates; they are not registered as tools available for scaffold configuration.
"""

import json
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any

from agents import FunctionTool
from agents.strict_schema import ensure_strict_json_schema
from agents.tool_context import ToolContext
from pydantic import TypeAdapter, ValidationError

from crux_scaffold.delegate_mailboxes import DelegateMailbox
from crux_scaffold.delegate_tasks import DelegateTasks
from crux_scaffold.openai_agents_sdk.brief_arguments import BriefArguments
from crux_scaffold.openai_agents_sdk.inbox_arguments import InboxArguments
from crux_scaffold.openai_agents_sdk.message_arguments import MessageArguments
from crux_scaffold.openai_agents_sdk.send_arguments import SendArguments
from crux_scaffold.openai_agents_sdk.task_arguments import TaskArguments
from crux_scaffold.tools import Arguments

_TOOL_RESULT = TypeAdapter(Any)


class CommunicationTools:
    """Expose the task coordinator's capabilities to SDK participants."""

    def __init__(
        self,
        tasks: DelegateTasks,
        orchestrator: str,
        wait_limit: float | None,
        mailbox_for: Callable[[str], DelegateMailbox | None],
    ) -> None:
        """Bind the run-owned coordinator and invocation-scoped mailbox lookup.

        :param tasks: Run-owned interactive tasks.
        :param orchestrator: Configured owner of task controls.
        :param wait_limit: Maximum inbox wait in seconds, or unlimited.
        :param mailbox_for: Resolve the caller’s task mailbox when a tool is invoked.
        """
        self._tasks = tasks
        self._orchestrator = orchestrator
        self._wait_limit = wait_limit
        self._mailbox_for = mailbox_for

    @staticmethod
    def _json_tool[A: Arguments](
        name: str, description: str, arguments: type[A], callback: Callable[[A], Awaitable[object]]
    ) -> FunctionTool:
        """Bind a validated input schema to a JSON-returning task operation.

        :param name: Exposed tool name.
        :param description: Model-visible capability.
        :param arguments: Strict input model.
        :param callback: Bound task operation.
        :returns: An SDK tool with the declared schema.
        """

        async def invoke(_: ToolContext[Any], raw: str) -> str:
            """Invoke the operation and serialize its receipt.

            :param raw: JSON arguments.
            :returns: JSON result or validation error.
            """
            try:
                return json.dumps(
                    _TOOL_RESULT.dump_python(await callback(arguments.model_validate_json(raw)), mode="json")
                )
            except (ValueError, ValidationError) as exc:
                return json.dumps({"error": str(exc)})

        return FunctionTool(
            name=name,
            description=description,
            on_invoke_tool=invoke,
            params_json_schema=ensure_strict_json_schema(arguments.model_json_schema()),
        )

    def dispatch(self, name: str, description: str) -> FunctionTool:
        """Bind a dispatch tool to one permitted target.

        :param name: Configured delegate.
        :param description: Its declared tool description.
        :returns: Background dispatch tool.
        """

        async def start(args: BriefArguments) -> object:
            """Start the assignment.

            :param args: New brief.
            :returns: Dispatch receipt.
            """
            return self._tasks.start(name, args.brief)

        return self._json_tool(
            name, description + " Starts in the background; collect results with delegate_inbox.", BriefArguments, start
        )

    def for_caller(self, name: str) -> list[FunctionTool]:
        """Select the controls for a caller.

        :param name: Configured caller identity.
        :returns: Its ordered task or mailbox tools.
        """
        if name != self._orchestrator:

            async def report(args: MessageArguments, *, question: bool) -> object:
                """Send a question or progress report from the active task.

                :param args: Message to deliver.
                :param question: Whether a reply is requested.
                :returns: Delivery receipt.
                :raises ValueError: When the caller has no active assignment.
                """
                mailbox = self._mailbox_for(name)
                if mailbox is None:
                    raise ValueError("No active delegate conversation")
                receipt = mailbox.ask_pi(args.message) if question else mailbox.report_progress(args.message)
                self._tasks.flush_events()
                return receipt

            return [
                self._json_tool(
                    "ask_pi",
                    "Ask the PI a question without interrupting it. Continue independent work.",
                    MessageArguments,
                    partial(report, question=True),
                ),
                self._json_tool(
                    "report_progress",
                    "Report completed work, evidence, blockers and next step to the PI.",
                    MessageArguments,
                    partial(report, question=False),
                ),
            ]

        async def send(args: SendArguments) -> object:
            """Send a follow-up.

            :param args: Validated tool arguments.
            :returns: Coordinator response.
            """
            return await self._tasks.send(**args.model_dump())

        async def stop(args: TaskArguments) -> object:
            """Interrupt the task.

            :param args: Validated tool arguments.
            :returns: Coordinator response.
            """
            return await self._tasks.stop(args.task_id)

        async def progress(args: TaskArguments) -> object:
            """Request progress.

            :param args: Validated tool arguments.
            :returns: Coordinator response.
            """
            return self._tasks.request_progress(args.task_id)

        async def inbox(args: InboxArguments) -> object:
            """Collect available mail and results.

            :param args: Validated tool arguments.
            :returns: Coordinator response.
            """
            limit = self._wait_limit
            seconds = args.wait_seconds if limit is None else min(args.wait_seconds, limit)
            return await self._tasks.inbox(seconds)

        tools = [
            self._json_tool(
                "send_message",
                "Steer or answer a delegate. Resumes ended conversations; interrupt=true "
                "stops active work before resuming. Use task IDs from dispatch/inbox.",
                SendArguments,
                send,
            ),
            self._json_tool(
                "interrupt_delegate", "Stop a delegate and await cleanup. Does not resume it.", TaskArguments, stop
            ),
            self._json_tool(
                "request_progress",
                "Ask an active delegate for a fresh progress report; returns a receipt, "
                "not the report. Read delegate_inbox for the response.",
                TaskArguments,
                progress,
            ),
            self._json_tool(
                "delegate_inbox",
                "Inspect all delegate status and messages and collect every ready result. "
                "wait_seconds=0 checks immediately; a positive wait wakes on any new message or task "
                "completion, failure or interruption, or returns when idle or timed out. Waiting never "
                "stops delegate work.",
                InboxArguments,
                inbox,
            ),
        ]
        return tools
