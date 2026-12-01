"""Warn when a changed Python or Bash function's cyclomatic complexity grows above ten."""

import argparse
import ast
import json
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any


def output(*args: str, source: str | None = None) -> str:
    """Run a read-only tool and return stdout.

    :param args: Program and arguments.
    :param source: Optional source text on stdin.
    :returns: Tool output.
    :raises subprocess.CalledProcessError: If the command fails.
    """
    return subprocess.run(args, input=source, text=True, capture_output=True, check=True).stdout


def names(node: ast.AST, prefix: str = "") -> Iterator[tuple[int, str]]:
    """Locate qualified Python names, including nested definitions.

    :param node: Current syntax subtree.
    :param prefix: Enclosing class or function.
    :yields: Definition line and qualified name.
    """
    for child in ast.iter_child_nodes(node):
        name = prefix
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = f"{prefix}.{child.name}" if prefix else child.name
            yield child.lineno, name
        yield from names(child, name)


def shell_nodes(tree: Any) -> Iterator[dict[str, Any]]:
    """Traverse the nodes in shfmt's JSON syntax tree.

    :param tree: JSON subtree.
    :yields: Shell syntax objects.
    """
    if isinstance(tree, dict):
        yield tree
        for value in tree.values():
            yield from shell_nodes(value)
    elif isinstance(tree, list):
        for item in tree:
            yield from shell_nodes(item)


def scores(path: Path, source: str) -> dict[str, tuple[int, int]]:
    """Measure Python or Bash functions without executing source code.

    :param path: Filename identifying the source language.
    :param source: Contents of the inspected revision.
    :returns: Mapping from function names to complexity and definition line.
    """
    if path.suffix in {".py", ".pyi"}:
        locations = dict(names(ast.parse(source)))
        diagnostics = json.loads(
            output(
                "ruff",
                "check",
                "--isolated",
                "--ignore-noqa",
                "--exit-zero",
                "--select",
                "C901",
                "--config",
                "lint.mccabe.max-complexity=0",
                "--output-format",
                "json",
                "--stdin-filename",
                str(path),
                "-",
                source=source,
            )
        )
        return {
            locations[d["location"]["row"]]: (int(d["message"].rsplit("(", 1)[1].split()[0]), d["location"]["row"])
            for d in diagnostics
        }
    result = {}
    for fn in shell_nodes(json.loads(output("shfmt", "-ln", "bash", "--to-json", source=source))):
        if fn.get("Type") == "FuncDecl":
            decisions = sum(
                1
                for n in shell_nodes(fn["Body"])
                if n.get("Type") in {"IfClause", "ForClause", "WhileClause"}
                or ("Then" in n and "Type" not in n)
                or n.get("Op") in {"&&", "||", ";;", ";&", ";;&"}
            )
            result[fn["Name"]["Value"]] = (1 + decisions, fn["Pos"]["Line"])
    return result


def regressions(base: str, paths: set[str]) -> Iterator[tuple[str, int, str]]:
    """Compare changed functions in maintained paths, following Git-detected renames.

    :param base: Base revision for this change.
    :param paths: Current tracked Python and Bash inputs selected by the workflow.
    :yields: Path, line and a warning describing a score increase above ten.
    """
    fields = iter(output("git", "diff", "--name-status", "-z", "--find-renames", base, "--").split("\0"))
    for status in fields:
        if not status:
            break
        old = next(fields)
        new = next(fields) if status.startswith("R") else old
        if new not in paths or status == "D":
            continue
        previous = {}
        extensions = {".py", ".pyi"} if Path(new).suffix in {".py", ".pyi"} else {".sh", ".bash"}
        if status != "A" and Path(old).suffix in extensions:
            previous = scores(Path(old), output("git", "show", f"{base}:{old}"))
        for name, (current, line) in scores(Path(new), Path(new).read_text()).items():
            before = previous.get(name, (0, 0))[0]
            if current > 10 and current > before:
                yield new, line, f"{name} complexity increased from {before} to {current}"


def main() -> None:
    """Read null-delimited input lists and print warnings to CI and the job summary."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("lists", nargs="+", type=Path)
    args = parser.parse_args()
    paths = {name for file in args.lists for name in file.read_text().split("\0") if name}
    for path, line, message in regressions(args.base, paths):
        escaped = (
            path.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A").replace(":", "%3A").replace(",", "%2C")
        )
        print(f"::warning file={escaped},line={line}::{message}")
        if summary := os.getenv("GITHUB_STEP_SUMMARY"):
            with Path(summary).open("a") as stream:
                print(f"- {path}:{line} — {message}", file=stream)


if __name__ == "__main__":
    main()
