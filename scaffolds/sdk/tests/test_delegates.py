"""Verify that one run owns its interactive delegate lifecycle."""

import asyncio
from collections.abc import Callable
from pathlib import Path

from test_interactive_delegates import interactive

from crux_scaffold.delegate_mailboxes import DelegateMailboxes
from crux_scaffold.openai_agents_sdk.delegates import Delegates
from crux_scaffold.scaffold import Scaffold


def test_runtime_recovers_delegate_tasks_on_entry(drop_in_dir: Path, assemble: Callable[..., Scaffold]) -> None:
    """Recover a persisted assignment through the run's delegation subsystem.

    :param drop_in_dir: Temporary SDK configuration.
    :param assemble: Scaffold factory with local model doubles.
    """
    interactive(drop_in_dir)
    scaffold = assemble(drop_in_dir)
    boxes = DelegateMailboxes(scaffold.context.state_dir / "delegates.sqlite")
    boxes.start("reviewer", "Review the result")

    async def run() -> None:
        """Enter the normal runtime and inspect the recovered task."""
        async with scaffold.resources():
            assert isinstance(scaffold.runtime.delegates, Delegates)
            assert scaffold.runtime.delegates.status()[0]["status"] == "interrupted"

    asyncio.run(run())
