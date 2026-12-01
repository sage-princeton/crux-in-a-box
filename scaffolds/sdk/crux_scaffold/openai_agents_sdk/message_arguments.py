"""Schema for message arguments."""

from __future__ import annotations

from crux_scaffold.tools import Arguments


# docstr-coverage:excused `TODO(AE-392): document MessageArguments.`
class MessageArguments(Arguments):
    message: str
