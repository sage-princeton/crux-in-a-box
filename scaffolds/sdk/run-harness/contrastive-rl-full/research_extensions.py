"""Reuse the installed SDK research loop and review gates without copying them."""

import importlib.util
import sys
from pathlib import Path

import crux_scaffold
from crux_scaffold.errors import InvalidDropInError

# TODO(AE-317): Replace the sibling-harness loader with shared research-library imports.
# https://linear.app/agent-evals/issue/AE-317
source = Path(crux_scaffold.__file__).resolve().parents[1] / "run-harness/tabpfn-full/tabpfn_extensions.py"
if not source.is_file():
    raise InvalidDropInError("The research run requires the SDK source tree with its TabPFN research example")
spec = importlib.util.spec_from_file_location("crux_drop_in.tabpfn_extensions", source)
module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]  # TODO(AE-388)
sys.modules[spec.name] = module  # type: ignore[union-attr]  # TODO(AE-388)
spec.loader.exec_module(module)  # type: ignore[union-attr]  # TODO(AE-388)
