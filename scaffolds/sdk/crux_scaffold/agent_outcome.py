"""Backend-independent result of a configured agent execution."""

from __future__ import annotations

from pydantic import BaseModel


class AgentOutcome(BaseModel):
    """Output of a configured agent execution and whether it completed its assignment."""

    final_output: str
    completed: bool
