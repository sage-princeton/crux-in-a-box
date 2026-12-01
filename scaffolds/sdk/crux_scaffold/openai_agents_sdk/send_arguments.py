"""Schema for send arguments."""

from __future__ import annotations

from crux_scaffold.openai_agents_sdk.task_arguments import TaskArguments


# docstr-coverage:excused `TODO(AE-392): document SendArguments.`
class SendArguments(TaskArguments):
    message: str
    reply_to: str | None = None
    interrupt: bool = False
