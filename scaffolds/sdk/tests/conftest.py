from pathlib import Path  # noqa: D100  # TODO(AE-397)

import pytest
from agents import set_tracing_disabled

from crux_scaffold.drop_in import DropInDirectory
from crux_scaffold.scaffold import Scaffold
from crux_scaffold.telemetry import NullTelemetry

import scripted  # noqa: F401  registers the scripted coding agent
from drop_ins import BASE_FILES, write_tree


@pytest.fixture(autouse=True)
# docstr-coverage:excused `TODO(AE-397): document no_sdk_trace_export.`
def no_sdk_trace_export():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    set_tracing_disabled(True)


@pytest.fixture
# docstr-coverage:excused `TODO(AE-397): document drop_in_dir.`
def drop_in_dir(tmp_path: Path) -> Path:
    return write_tree(tmp_path / "drop-in", BASE_FILES)


@pytest.fixture
# docstr-coverage:excused `TODO(AE-397): document slept.`
def slept() -> list[float]:
    return []


@pytest.fixture
def assemble(tmp_path, slept):  # type: ignore[no-untyped-def]  # noqa: DOC101, DOC103, DOC106, DOC107, DOC201  # TODO(AE-397, AE-398)
    """Build a Scaffold from a drop-in directory with scripted models and a recorded sleep."""

    # docstr-coverage:excused `TODO(AE-397): document sleep.`
    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    # docstr-coverage:excused `TODO(AE-397): document build.`
    def build(root: Path, models=None, env=None, telemetry=None) -> Scaffold:  # type: ignore[no-untyped-def]  # TODO(AE-398)
        env = {"CRUX_MODEL": "unscripted"} if env is None else env
        return Scaffold(
            DropInDirectory.load(root),
            env,
            state_dir=tmp_path / "state",
            telemetry=telemetry or NullTelemetry(),
            sleep=sleep,
            runtime_overrides={"models": models or {}},
        )

    return build
