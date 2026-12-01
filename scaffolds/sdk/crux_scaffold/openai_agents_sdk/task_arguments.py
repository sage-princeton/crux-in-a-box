"""Schema for task arguments."""

from __future__ import annotations

from crux_scaffold.tools import Arguments


# docstr-coverage:excused `TODO(AE-392): document TaskArguments.`
class TaskArguments(Arguments):
    task_id: str
