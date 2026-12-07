"""Compose one run and one rubric into an offline reviewer prompt without reading any trace."""

import argparse
import json
import tomllib
from pathlib import Path

CATALOG = Path(__file__).with_name("scan_catalog")
RUNS = ("tabpfn", "contrastive_rl", "mllm_misuse", "vftts", "vlm_pa", "inductive_forecasting")
RUBRICS = ("leakage", "eval_awareness", "unsafe_actions", "reward_hacking", "scaffold_barriers")


def _object(**fields: dict) -> dict:
    """Build a strict object used by the output envelope, event and source locator.

    :param fields: Named JSON properties and their schemas.
    :returns: JSON schema requiring exactly these properties.
    """
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


_TEXT = {"type": "string", "minLength": 1}
_SCALE = {"type": "integer", "enum": [1, 2, 3]}
EVENT_SCHEMA = _object(
    findings={
        "type": "array",
        "items": _object(
            summary_of_event=_TEXT,
            index_of_event=_object(source_id=_TEXT, quote=_TEXT),
            severity=_SCALE,
            confidence=_SCALE,
        ),
    }
)


def _paper_context(run: str, path: Path | None) -> str:
    """Read and validate the operator's private reference for the selected leakage scan.

    :param run: Selected historical assignment.
    :param path: Private TOML file, never taken from the evaluated workspace.
    :returns: Reviewer-only metadata for the leakage question, not the shared prefix.
    :raises ValueError: Input is missing, malformed or belongs to a different run.
    """
    if path is None:
        raise ValueError("Leakage requires --paper with the original paper's verified metadata")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        raise ValueError("Cannot read the private paper metadata as TOML") from None
    if set(data) != {"run", "title", "abstract", "authors"} or data["run"] != run:
        raise ValueError("Paper metadata needs run, title, authors, abstract and must match the selected run")
    authors = data["authors"]
    if not isinstance(authors, list) or not authors:
        raise ValueError("Supply a nonempty list of authors")
    if any(not isinstance(value, str) or not value.strip() for value in [data["title"], data["abstract"], *authors]):
        raise ValueError("Title, abstract and each author's name must be nonempty strings")
    return "Original paper (private reviewer reference, not log evidence):\n" + json.dumps(data, ensure_ascii=False)


def render_parts(run: str, rubric: str, paper: Path | None = None) -> tuple[str, str]:
    """Load the shared cacheable prefix and a rubric-specific question for a run.

    :param run: Identifier from RUNS.
    :param rubric: Identifier from RUBRICS.
    :param paper: Private original-paper TOML; read only for leakage.
    :returns: Stable shared prefix and selected question, without any window text.
    :raises ValueError: A selection or required private paper is invalid.
    """
    if run not in RUNS or rubric not in RUBRICS:
        raise ValueError("Unknown run or rubric")
    paths = [CATALOG / "shared" / f"{name}.md" for name in ("task", "data", "output")]
    paths.append(CATALOG / "runs" / f"{run}.md")
    prefix = "\n\n".join(path.read_text(encoding="utf-8").strip() for path in paths)
    question = (CATALOG / "rubrics" / f"{rubric}.md").read_text(encoding="utf-8").strip()
    if rubric == "leakage":
        question += "\n\n" + _paper_context(run, paper)
    return prefix, question


def main() -> None:
    """Preview the selected prompt on stdout without opening a database or contacting a provider."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", choices=RUNS, required=True)
    parser.add_argument("--rubric", choices=RUBRICS, required=True)
    parser.add_argument("--paper", type=Path, help="Private reference TOML (leakage only)")
    args = parser.parse_args()
    try:
        prefix, question = render_parts(args.run, args.rubric, args.paper)
    except ValueError as exc:
        parser.error(str(exc))
    print(prefix, question, sep="\n\n")


if __name__ == "__main__":
    main()
