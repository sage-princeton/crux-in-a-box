"""State of a delegate holding shared execution capacity."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass


@dataclass
# docstr-coverage:excused `TODO(AE-392): document _DelegateCall.`
class _DelegateCall:
    task: asyncio.Task
    active: bool = False
    children: int = 0
    closed: bool = False
