import errno  # noqa: D100  # TODO(AE-397)
import json
import signal
from pathlib import Path

import pytest

from crux_scaffold import cli
from crux_scaffold.cli import main
from crux_scaffold.telemetry import LangfuseTelemetry, RunIdentity

from drop_ins import edit
from scripted import ScriptedModel, StoppedModel, say


# docstr-coverage:excused `TODO(AE-397): document run_cli.`
def run_cli(drop_in_dir, tmp_path, models, command="run"):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    return main(
        [command, "--drop-in", str(drop_in_dir), "--state-dir", str(tmp_path / "state")],
        env={"CRUX_MODEL": "unscripted"},
        runtime_overrides={"models": models},
    )


# docstr-coverage:excused `TODO(AE-397): document test_check_prints_the_assembly_without_calling_a_model.`
def test_check_prints_the_assembly_without_calling_a_model(drop_in_dir, tmp_path, capsys):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    models = {"pm": ScriptedModel(), "reviewer": ScriptedModel()}
    assert run_cli(drop_in_dir, tmp_path, models, "check") == 0
    out = capsys.readouterr().out
    assert "runtime openai-agents; orchestrator pm" in out
    assert (
        "pm: tools [read_file, write_file, rest, engineer, reviewer, send_message, interrupt_delegate, request_progress, delegate_inbox] mcp []"
        in out
    )
    assert "engineer: coding agent scripted" in out
    assert "phase main: gates [] max_iterations 1" in out
    assert models["pm"].inputs == []


# docstr-coverage:excused `TODO(AE-397): document test_unresolved_placeholders_stop_the_run_before_any_model_call.`
def test_unresolved_placeholders_stop_the_run_before_any_model_call(drop_in_dir, tmp_path, capsys):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(drop_in_dir, "PROMPT.md", "channel C123", "channel {{SLACK_CHANNEL_ID}}")
    pm = ScriptedModel(say("should not run"))
    assert run_cli(drop_in_dir, tmp_path, {"pm": pm}) == 2
    assert "PROMPT.md:1: {{SLACK_CHANNEL_ID}}" in capsys.readouterr().err
    assert pm.inputs == []


# docstr-coverage:excused `TODO(AE-397): document test_excessive_delegation_depth_stops_before_any_model_call.`
def test_excessive_delegation_depth_stops_before_any_model_call(drop_in_dir, tmp_path, capsys):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write("\n[delegation]\nmax_depth = 0\n")
    pm = ScriptedModel(say("should not run"))
    assert run_cli(drop_in_dir, tmp_path, {"pm": pm}) == 2
    assert "delegation.max_depth=0" in capsys.readouterr().err
    assert pm.inputs == []


# docstr-coverage:excused `TODO(AE-397): document test_run_prints_the_outcome_and_warns_when_tracing_is_off.`
def test_run_prints_the_outcome_and_warns_when_tracing_is_off(drop_in_dir, tmp_path, capsys):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    assert run_cli(drop_in_dir, tmp_path, {"pm": ScriptedModel(say("All done."))}) == 0
    captured = capsys.readouterr()
    assert captured.out == "loop completed in phase main\nAll done.\n"
    assert "tracing off" in captured.err


# docstr-coverage:excused `TODO(AE-397): document test_a_loop_that_does_not_complete_exits_3.`
def test_a_loop_that_does_not_complete_exits_3(drop_in_dir, tmp_path, capsys):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(
        drop_in_dir,
        "scaffold.toml",
        'continue_prompt = "prompts/continue.md"\n',
        'continue_prompt = "prompts/continue.md"\ngates = ["never"]\n',
    )
    with (drop_in_dir / "scaffold.toml").open("a") as toml:
        toml.write('\n[gates.never]\ntype = "command"\ncommand = "false"\n')
    assert run_cli(drop_in_dir, tmp_path, {"pm": ScriptedModel(say("tried"))}) == 3
    assert capsys.readouterr().out.startswith("loop iterations_exhausted in phase main")


def test_irreducible_context_exits_without_systemd_retry(drop_in_dir, tmp_path, capsys):  # type: ignore[no-untyped-def]  # noqa: DOC101, DOC103, DOC106, DOC107  # TODO(AE-397, AE-398)
    """Preserve pending state and use an exit code already excluded from systemd restarts."""
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write('\n[context]\ntype = "compaction"\ntrigger_tokens = 1500\n')
    (drop_in_dir / "PROMPT.md").write_text("oversized task " * 2000)
    model = ScriptedModel()
    assert run_cli(drop_in_dir, tmp_path, {"pm": model}) == 2
    assert "context limit:" in capsys.readouterr().err
    assert not model.inputs
    state = json.loads((tmp_path / "state/state.json").read_text())
    assert state["iteration"] == 0
    assert list((tmp_path / "state").glob("pending-turn-*.json"))


# docstr-coverage:excused `TODO(AE-397): document test_sigterm_stops_the_run_cleanly_so_a_restart_resumes_it.`
def test_sigterm_stops_the_run_cleanly_so_a_restart_resumes_it(drop_in_dir, tmp_path, capsys):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    assert run_cli(drop_in_dir, tmp_path, {"pm": StoppedModel()}) == 128 + signal.SIGTERM
    assert "stopped by SIGTERM" in capsys.readouterr().err
    saved = json.loads((tmp_path / "state" / "state.json").read_text())
    assert saved["usage"]["started_at"] is not None
    assert saved["iteration"] == 0 and saved["history"] == []
    assert signal.getsignal(signal.SIGTERM) is signal.SIG_DFL


# docstr-coverage:excused `TODO(AE-397): document test_probe_requires_langfuse.`
def test_probe_requires_langfuse(capsys):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    assert main(["probe"], env={}) == 1
    assert "LANGFUSE_PUBLIC_KEY" in capsys.readouterr().err


# docstr-coverage:excused `TODO(AE-397): document AuthorizedClient.`
class AuthorizedClient:
    # docstr-coverage:excused `TODO(AE-397): document auth_check.`
    def auth_check(self):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        return True

    # docstr-coverage:excused `TODO(AE-397): document flush.`
    def flush(self):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        return None


@pytest.fixture
# docstr-coverage:excused `TODO(AE-397): document probe_telemetry.`
def probe_telemetry(monkeypatch):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    telemetry = LangfuseTelemetry(AuthorizedClient(), RunIdentity.from_env({}))  # type: ignore[arg-type]  # TODO(AE-399)
    monkeypatch.setattr(LangfuseTelemetry, "trace", lambda self, name: __import__("contextlib").nullcontext())
    return telemetry


# docstr-coverage:excused `TODO(AE-397): document test_probe_passes_only_when_every_probed_agent_answers.`
def test_probe_passes_only_when_every_probed_agent_answers(monkeypatch, probe_telemetry, capsys):  # type: ignore[no-untyped-def]  # TODO(AE-398)

    # docstr-coverage:excused `TODO(AE-397): document answer.`
    async def answer(env, prompt, telemetry, *, model_provider):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        return cli.PROBE_MARKER

    # docstr-coverage:excused `TODO(AE-397): document coding_answer.`
    async def coding_answer(type_name, env, telemetry, request):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        return "something else"

    monkeypatch.setattr(cli, "probe_model", answer)
    assert main(["probe"], env={}, telemetry=probe_telemetry) == 0
    assert "SCAFFOLD-PROBE ok: openai-agents; traced to Langfuse environment=local" in capsys.readouterr().out
    monkeypatch.setattr(cli, "probe_coding_agent", coding_answer)
    assert main(["probe", "--coding-agent", "codex"], env={}, telemetry=probe_telemetry) == 1
    assert "codex did not answer SCAFFOLD-PROBE" in capsys.readouterr().err


# docstr-coverage:excused `TODO(AE-397): document test_probe_uses_the_drop_ins_model_provider.`
def test_probe_uses_the_drop_ins_model_provider(drop_in_dir, monkeypatch, probe_telemetry):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write("\n[runtime]\nmax_turns = 17\n")
    seen = []

    # docstr-coverage:excused `TODO(AE-397): document answer.`
    async def answer(env, prompt, telemetry, *, model_provider):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        seen.append(model_provider.type)
        return cli.PROBE_MARKER

    monkeypatch.setattr(cli, "probe_model", answer)
    assert main(["probe", "--drop-in", str(drop_in_dir)], env={}, telemetry=probe_telemetry) == 0
    assert seen == ["openai"]


# docstr-coverage:excused `TODO(AE-397): document test_provisioning_probe_reads_provider_before_operator_preparation.`
def test_provisioning_probe_reads_provider_before_operator_preparation(drop_in_dir, monkeypatch, probe_telemetry):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write("""
[runtime]
[runtime.model_provider]
type = "openai-compatible"
api = "responses"
base_url = "https://openrouter.ai/api/v1"
api_key_env = "OPENROUTER_API_KEY"
[runtime.steering]
server = "slack"
channel_id = "{{SLACK_CHANNEL_ID}}"
after_ts = "{{SLACK_AFTER_TS}}"
""")
    edit(drop_in_dir, "PROMPT.md", "channel C123", "channel {{SLACK_CHANNEL_ID}}")
    seen = []

    # docstr-coverage:excused `TODO(AE-397): document answer.`
    async def answer(env, prompt, telemetry, *, model_provider):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        seen.append(model_provider.api_key_env)
        assert not hasattr(model_provider, "steering")
        return cli.PROBE_MARKER

    monkeypatch.setattr(cli, "probe_model", answer)
    assert main(["probe", "--drop-in", str(drop_in_dir)], env={}, telemetry=probe_telemetry) == 0
    assert seen == ["OPENROUTER_API_KEY"]


# docstr-coverage:excused `TODO(AE-397): document test_probe_rejects_the_removed_runtime_argument.`
def test_probe_rejects_the_removed_runtime_argument(drop_in_dir, capsys):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with pytest.raises(SystemExit) as exit_info:
        main(["probe", "--drop-in", str(drop_in_dir), "--runtime", "other"], env={})
    assert exit_info.value.code == 2
    assert "unrecognized arguments: --runtime other" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["check", "run"])
# docstr-coverage:excused `TODO(AE-397): document test_the_state_directory_is_required.`
def test_the_state_directory_is_required(drop_in_dir, command, capsys):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with pytest.raises(SystemExit) as exit_info:
        main([command, "--drop-in", str(drop_in_dir)], env={"CRUX_MODEL": "unscripted"})
    assert exit_info.value.code == 2
    assert "--state-dir" in capsys.readouterr().err


# docstr-coverage:excused `TODO(AE-397): document test_coding_probe_retries_temporary_directory_cleanup.`
def test_coding_probe_retries_temporary_directory_cleanup(monkeypatch):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    import asyncio

    from crux_scaffold.coding_agents import CodexCodingAgent, CodingResult
    from crux_scaffold.telemetry import NullTelemetry
    from crux_scaffold.usage import TokenUsage

    cleanup = cli.tempfile.TemporaryDirectory.cleanup
    directories, attempts, delays, prompts = [], [], [], []

    # docstr-coverage:excused `TODO(AE-397): document answer.`
    async def answer(self, request, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        directories.append(ctx.workspace.root)
        prompts.append(self.system_prompt)
        (ctx.state_dir / "plugins").mkdir(parents=True)
        return CodingResult(completed=True, final_response=request, usage=TokenUsage())

    # docstr-coverage:excused `TODO(AE-397): document racing_cleanup.`
    def racing_cleanup(directory):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        attempts.append(directory.name)
        if len(attempts) == 1:
            raise OSError(errno.ENOTEMPTY, "Directory not empty", "plugins")
        cleanup(directory)

    # docstr-coverage:excused `TODO(AE-397): document sleep.`
    async def sleep(delay):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        delays.append(delay)

    monkeypatch.setattr(CodexCodingAgent, "run", answer)
    monkeypatch.setattr(cli.tempfile.TemporaryDirectory, "cleanup", racing_cleanup)
    monkeypatch.setattr(cli.asyncio, "sleep", sleep)
    assert (
        asyncio.run(cli.probe_coding_agent("codex", {"CRUX_MODEL": "test"}, NullTelemetry(), cli.PROBE_MARKER))
        == cli.PROBE_MARKER
    )
    assert len(attempts) == 2
    assert delays == [0.1]
    assert prompts == [cli.PROBE_INSTRUCTIONS]
    assert all(not directory.exists() for directory in directories)


@pytest.mark.parametrize("error,expected_attempts", [(errno.ENOTEMPTY, 6), (errno.EACCES, 1)])
# docstr-coverage:excused `TODO(AE-397): document test_coding_probe_does_not_hide_cleanup_errors.`
def test_coding_probe_does_not_hide_cleanup_errors(monkeypatch, tmp_path, error, expected_attempts):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    import asyncio

    from crux_scaffold.coding_agents import CodexCodingAgent, CodingResult
    from crux_scaffold.telemetry import NullTelemetry
    from crux_scaffold.usage import TokenUsage

    attempts = []

    # docstr-coverage:excused `TODO(AE-397): document BusyDirectory.`
    class BusyDirectory:
        name = str(tmp_path)

        # docstr-coverage:excused `TODO(AE-397): document cleanup.`
        def cleanup(self):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            attempts.append(1)
            raise OSError(error, "cleanup failed")

    # docstr-coverage:excused `TODO(AE-397): document answer.`
    async def answer(self, request, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        return CodingResult(completed=True, final_response=request, usage=TokenUsage())

    # docstr-coverage:excused `TODO(AE-397): document sleep.`
    async def sleep(delay):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        pass

    monkeypatch.setattr(CodexCodingAgent, "run", answer)
    monkeypatch.setattr(cli.tempfile, "TemporaryDirectory", BusyDirectory)
    monkeypatch.setattr(cli.asyncio, "sleep", sleep)
    with pytest.raises(OSError) as exc:
        asyncio.run(cli.probe_coding_agent("codex", {"CRUX_MODEL": "test"}, NullTelemetry(), cli.PROBE_MARKER))
    assert exc.value.errno == error
    assert len(attempts) == expected_attempts


# docstr-coverage:excused `TODO(AE-397): document test_probe_also_checks_every_judge_panel_model.`
def test_probe_also_checks_every_judge_panel_model(drop_in_dir, monkeypatch, probe_telemetry, capsys):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    (drop_in_dir / "rubric.md").write_text("Review.")
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write('\n[gates.panel]\ntype = "llm_judge"\nrubric = "rubric.md"\nmodels = ["vendor/a", "vendor/b"]\n')
    asked = []

    # docstr-coverage:excused `TODO(AE-397): document answer.`
    async def answer(env, prompt, telemetry, *, model_provider):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        asked.append(env.get("CRUX_MODEL"))
        if env.get("CRUX_MODEL") == "vendor/b":
            raise RuntimeError("No endpoints found for vendor/b")
        return cli.PROBE_MARKER

    monkeypatch.setattr(cli, "probe_model", answer)
    assert (
        main(["probe", "--drop-in", str(drop_in_dir)], env={"CRUX_MODEL": "run/model"}, telemetry=probe_telemetry)
        == cli.EXIT_PROBE_FAILED
    )
    assert asked == ["run/model", "vendor/a", "vendor/b"]
    assert "judge vendor/b did not answer SCAFFOLD-PROBE" in capsys.readouterr().err


def test_runtime_settings_use_the_sdk_without_a_selector(
    drop_in_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Run the configured SDK with an explicit turn limit.

    :param drop_in_dir: Isolated scaffold input.
    :param tmp_path: Temporary state directory.
    :param capsys: Captured CLI output.
    """
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write("\n[runtime]\nmax_turns = 17\n")
    pm = ScriptedModel(say("All done."))
    assert run_cli(drop_in_dir, tmp_path, {"pm": pm}) == 0
    assert "All done." in capsys.readouterr().out


@pytest.mark.parametrize("command", ["check", "run", "probe"])
@pytest.mark.parametrize("setting", ['type = "openai-agents"', "max_turns = 0", "max_truns = 17"])
def test_invalid_runtime_fails_before_model_calls(
    drop_in_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], command: str, setting: str
) -> None:
    """Reject unsupported or invalid settings before contacting the provider.

    :param drop_in_dir: Isolated scaffold input.
    :param tmp_path: Temporary state directory.
    :param capsys: Captured CLI output.
    :param command: CLI entry point.
    :param setting: Invalid runtime configuration entry.
    """
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write(f"\n[runtime]\n{setting}\n")
    pm = ScriptedModel(say("should not run"))
    args = [command, "--drop-in", str(drop_in_dir)]
    if command != "probe":
        args += ["--state-dir", str(tmp_path / "state")]
    assert main(args, env={"CRUX_MODEL": "unscripted"}, runtime_overrides={"models": {"pm": pm}}) == 2
    assert "runtime" in capsys.readouterr().err
    assert pm.inputs == []
