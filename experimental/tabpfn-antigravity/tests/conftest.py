"""Isolate the SDK registrations made when the experiment imports its TabPFN helpers."""

from unittest.mock import patch

from crux_scaffold import gates, loop
from crux_scaffold.components import Registry

# The experiment imports the extension by its filename. The SDK loads the same
# file as a drop-in, so each import needs its own gate and loop registrations.
with patch.object(gates, "GATES", Registry("gate")), patch.object(loop, "LOOPS", Registry("loop")):
    import tabpfn_extensions  # noqa: F401
