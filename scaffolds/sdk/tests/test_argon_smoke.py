"""The Argon smoke drop-in completes its single phase with a background reviewer whose report is collected."""

import asyncio
import json
import shutil
from pathlib import Path

from crux_scaffold.drop_in import DropInDirectory
from crux_scaffold.scaffold import Scaffold
from crux_scaffold.telemetry import NullTelemetry

from scripted import ScriptedModel, call, say

ROOT = Path(__file__).resolve().parents[1] / "run-harness" / "google-argon-smoke-test"
ENV = {"CRUX_MODEL": "google/gemini-4-argon", "OPENROUTER_API_KEY": "fixture"}


def test_smoke_collects_the_reviewer_report_before_its_gate(tmp_path: Path) -> None:
    """The researcher writes the probe, collects the reviewer's report and passes the note gate within budget.

    :param tmp_path: Temporary copy of the drop-in and its state.
    """
    root = shutil.copytree(ROOT, tmp_path / "drop-in")
    researcher = ScriptedModel(
        call("write_file", {"path": "SMOKE.md", "content": "SCAFFOLD-PROBE\n"}, "write"),
        call("reviewer", {"brief": "Read SMOKE.md and report its contents."}, "start"),
        call("delegate_inbox", {"wait_seconds": 30}, "collect"),
        say("SCAFFOLD-PROBE"),
    )
    reviewer = ScriptedModel(call("read_file", {"path": "SMOKE.md"}, "read"), say("SMOKE.md: SCAFFOLD-PROBE"))
    scaffold = Scaffold(
        DropInDirectory.load(root),
        ENV,
        state_dir=tmp_path / "state",
        telemetry=NullTelemetry(),
        runtime_overrides={"models": {"researcher": researcher, "reviewer": reviewer}},
    )
    outcome = asyncio.run(scaffold.run())
    assert (outcome.status, outcome.final_output) == ("completed", "SCAFFOLD-PROBE")
    assert "SMOKE.md: SCAFFOLD-PROBE" in json.dumps(researcher.inputs[3], default=str)
    assert scaffold.state.history[-1].gates[0].passed
    assert scaffold.state.usage.by_source["reviewer"].input_tokens > 0
