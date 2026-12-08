"""Exercise numbered job selections and backward-compatible aliases."""

import argparse
import sys

import pytest
from analysis.pipeline.phase_cli import phase_arguments


@pytest.mark.parametrize(
    "selection,stage",
    [
        ("1", "export"),
        ("2", "dedupe"),
        ("3", "enrich"),
        ("export", "export"),
        ("dedupe", "dedupe"),
        ("enrich", "enrich"),
        ("all", "all"),
    ],
)
def test_phase_aliases(monkeypatch: pytest.MonkeyPatch, selection: str, stage: str) -> None:
    """Keep old task commands working when callers use numbered phases.

    :param monkeypatch: Isolated command-line arguments.
    :param selection: Number or alias entered by the operator.
    :param stage: Expected task command.
    """
    arguments = ["pipeline", selection, "--run-slug", "run", "--snapshot", "snapshot"]
    if stage != "enrich":
        arguments += ["--to-time", "2026-12-08T00:00:00Z"]
    monkeypatch.setattr(sys, "argv", arguments)
    assert phase_arguments(argparse.ArgumentParser()).stage == stage
