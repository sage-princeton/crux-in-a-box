"""Exercise cross-revision complexity warnings through the workflow helper."""

import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(("before", "after", "warns"), [(9, 10, True), (10, 10, False), (11, 10, False)])
@pytest.mark.parametrize("suffix", ["py", "sh"])
def test_complexity_warns_only_on_growth_above_ten(
    tmp_path: Path, before: int, after: int, warns: bool, suffix: str
) -> None:
    """Exercise both languages across a Git revision and its working tree.

    :param tmp_path: Temporary repository.
    :param before: Original branch count.
    :param after: Updated branch count.
    :param warns: Expected annotation.
    :param suffix: Source language extension.
    """

    def write(branches: int) -> None:
        """Write a function with the requested number of choices.

        :param branches: Decision count in the new fixture.
        """
        if suffix == "py":
            source = "def probe(n):\n" + "".join(f"    if n == {i}: return {i}\n" for i in range(branches))
        else:
            source = (
                "probe() {\n" + "".join(f"if [[ $1 == {i} ]]; then return {i}; fi\n" for i in range(branches)) + "}\n"
            )
        (tmp_path / f"test.{suffix}").write_text(source)

    write(before)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", f"test.{suffix}"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@localhost", "commit", "-qm", "base"],
        cwd=tmp_path,
        check=True,
    )
    write(after)
    (tmp_path / "inputs").write_bytes(f"test.{suffix}\0".encode())
    result = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("quality_complexity.py")), "HEAD", "inputs"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=True,
    )
    assert ("::warning" in result.stdout) is warns
