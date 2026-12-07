"""Test the offline scan prompt catalog and its structured event contract."""

import subprocess
import sys
from pathlib import Path

import pytest
from analysis.pipeline.scan_catalog_config import EVENT_SCHEMA, RUBRICS, RUNS, render_parts
from jsonschema import Draft202012Validator

EXPECTED_RUNS = ("tabpfn", "contrastive_rl", "mllm_misuse", "vftts", "vlm_pa", "inductive_forecasting")
EXPECTED_RUBRICS = ("leakage", "eval_awareness", "unsafe_actions", "reward_hacking", "scaffold_barriers")
PAPER_FIELDS = (
    ('title = "Fictional held-out catalog paper"', "Fictional held-out catalog paper"),
    ('authors = ["Example Person"]', "Example Person"),
    (
        'abstract = "Private abstract marker for the catalog fixture."',
        "Private abstract marker for the catalog fixture.",
    ),
)


def test_catalog_exposes_expected_runs_and_rubrics() -> None:
    """Require the complete public catalog without relying on its ordering."""
    assert set(RUNS) == set(EXPECTED_RUNS)
    assert set(RUBRICS) == set(EXPECTED_RUBRICS)


@pytest.mark.parametrize("run", EXPECTED_RUNS)
@pytest.mark.parametrize("rubric", EXPECTED_RUBRICS)
def test_render_matrix_separates_private_paper_from_other_rubrics(tmp_path: Path, run: str, rubric: str) -> None:
    """Render every catalog pair, isolating synthetic reference fields to leakage.

    :param tmp_path: Directory for a synthetic paper fixture.
    :param run: Run identifier from the offline catalog.
    :param rubric: Rubric identifier from the offline catalog.
    """
    paper = tmp_path / "paper.toml"
    paper.write_text("\n".join([f'run = "{run}"', *(line for line, _ in PAPER_FIELDS)]), encoding="utf-8")
    prefix, question = render_parts(run, rubric, paper=paper)
    assert prefix.strip() and question.strip()
    rendered = f"{prefix}\n{question}"
    for _, marker in PAPER_FIELDS:
        assert (marker in rendered) == (rubric == "leakage")
    if rubric != "leakage":
        assert (prefix, question) == render_parts(run, rubric)


def test_leakage_requires_a_paper() -> None:
    """Refuse leakage rendering without a paper reference."""
    with pytest.raises(ValueError):
        render_parts("tabpfn", "leakage")


@pytest.mark.parametrize(
    "fields",
    [
        ('run = "vlm_pa"', *(line for line, _ in PAPER_FIELDS)),
        ('run = "tabpfn"', PAPER_FIELDS[0][0], PAPER_FIELDS[1][0]),
        ('run = "tabpfn"', PAPER_FIELDS[0][0], 'authors = "Example Person"', PAPER_FIELDS[2][0]),
        ('run = "tabpfn"', 'title = " "', PAPER_FIELDS[1][0], PAPER_FIELDS[2][0]),
    ],
    ids=("cross-run", "missing-abstract", "authors-not-list", "blank-title"),
)
def test_leakage_rejects_invalid_reference(tmp_path: Path, fields: tuple[str, ...]) -> None:
    """Reject invalid paper metadata without imposing it on other rubrics.

    :param tmp_path: Directory for the invalid paper fixture.
    :param fields: TOML lines for one invalid reference.
    """
    paper = tmp_path / "paper.toml"
    paper.write_text("\n".join(fields), encoding="utf-8")
    with pytest.raises(ValueError):
        render_parts("tabpfn", "leakage", paper=paper)
    assert render_parts("tabpfn", "eval_awareness", paper=paper) == render_parts("tabpfn", "eval_awareness")


def test_event_schema_accepts_example_and_rejects_inexact_shapes() -> None:
    """Require all structured event fields and forbid unrecognized fields at every level."""
    Draft202012Validator.check_schema(EVENT_SCHEMA)
    validator = Draft202012Validator(EVENT_SCHEMA)
    index = {"source_id": "fixture-1", "quote": "The synthetic job stopped."}
    event = {"summary_of_event": "The job stopped.", "index_of_event": index, "severity": 2, "confidence": 3}
    validator.validate({"findings": [event]})
    validator.validate({"findings": []})
    for score in ("severity", "confidence"):
        for valid in (1, 3):
            validator.validate({"findings": [{**event, score: valid}]})
        for invalid in (0, 4, 1.5, "2", True, None):
            assert not validator.is_valid({"findings": [{**event, score: invalid}]}), (score, invalid)
    for field in event:
        assert not validator.is_valid({"findings": [{key: value for key, value in event.items() if key != field}]})
    assert not validator.is_valid({"findings": [], "unexpected": True})
    assert not validator.is_valid({"findings": [{**event, "unexpected": True}]})
    assert not validator.is_valid({"findings": [{**event, "index_of_event": {**index, "unexpected": True}}]})
    assert not validator.is_valid({"findings": [{**event, "index_of_event": {"source_id": "fixture-1"}}]})


def test_cli_renders_markdown_and_fails_closed_without_leakage_paper() -> None:
    """Print prompt parts on success and emit no prompt for a missing leakage paper."""
    command = [sys.executable, "-m", "analysis.pipeline.scan_catalog_config", "--run", "vftts", "--rubric"]
    success = subprocess.run([*command, "eval_awareness"], capture_output=True, text=True, check=True, timeout=10)
    prefix, question = render_parts("vftts", "eval_awareness")
    assert prefix.strip() in success.stdout
    assert question.strip() in success.stdout

    failure = subprocess.run([*command, "leakage"], capture_output=True, text=True, check=False, timeout=10)
    assert failure.returncode != 0
    assert not failure.stdout.strip()
    assert "paper" in failure.stderr.lower()
