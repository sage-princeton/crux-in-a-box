import time  # noqa: D100  # TODO(AE-397)
from pathlib import Path

import pytest

from crux_scaffold.errors import ToolError
from crux_scaffold.workspace import Workspace


@pytest.fixture
# docstr-coverage:excused `TODO(AE-397): document ws.`
def ws(tmp_path: Path) -> Workspace:
    (tmp_path / "workspace").mkdir()
    return Workspace(tmp_path / "workspace")


@pytest.mark.parametrize("rel", ["../outside.txt", "/etc/passwd", "site/../../outside.txt"])
# docstr-coverage:excused `TODO(AE-397): document test_paths_outside_the_workspace_are_rejected.`
def test_paths_outside_the_workspace_are_rejected(ws, rel):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with pytest.raises(ToolError, match="outside the workspace"):
        ws.resolve(rel)


# docstr-coverage:excused `TODO(AE-397): document test_symlinks_cannot_escape_the_workspace.`
def test_symlinks_cannot_escape_the_workspace(ws, tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "key.txt").write_text("nope")
    (ws.root / "link").symlink_to(tmp_path / "secret")
    with pytest.raises(ToolError, match="outside the workspace"):
        ws.read_file("link/key.txt")


# docstr-coverage:excused `TODO(AE-397): document test_write_then_read_creates_parent_directories.`
def test_write_then_read_creates_parent_directories(ws):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    assert ws.write_file("site/content/new.json", "[]") == "wrote 2 characters to site/content/new.json"
    assert ws.read_file("site/content/new.json") == "[]"


# docstr-coverage:excused `TODO(AE-397): document test_list_files_is_recursive_and_skips_tool_directories.`
def test_list_files_is_recursive_and_skips_tool_directories(ws):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    for rel in ("a.txt", "site/b.py", ".git/HEAD", "site/__pycache__/b.pyc"):
        ws.write_file(rel, "x")
    assert ws.list_files(".").splitlines() == ["a.txt", "site/b.py"]


# docstr-coverage:excused `TODO(AE-397): document test_run_shell_runs_in_the_workspace_and_reports_the_exit_code.`
def test_run_shell_runs_in_the_workspace_and_reports_the_exit_code(ws):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    first, rest = ws.run_shell("pwd; exit 3", 10).split("\n", 1)
    assert first == "exit_code=3"
    assert Path(rest.strip()).resolve() == ws.root.resolve()


# docstr-coverage:excused `TODO(AE-397): document test_run_shell_kills_the_whole_command_on_timeout_and_keeps_its_output.`
def test_run_shell_kills_the_whole_command_on_timeout_and_keeps_its_output(ws):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    started = time.monotonic()
    out = ws.run_shell("echo early; sleep 5; echo late", 1)
    assert out == "exit_code=timeout after 1s\nearly\nkilled at the 1s timeout"
    assert time.monotonic() - started < 3


# docstr-coverage:excused `TODO(AE-397): document test_run_shell_keeps_the_tail_of_long_output.`
def test_run_shell_keeps_the_tail_of_long_output(ws):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    out = ws.run_shell("python3 -c \"print('x' * 30000 + 'END')\"", 10)
    assert out.startswith("exit_code=0\n... ")
    assert out.rstrip().endswith("END")
    assert len(out) < 20_200
