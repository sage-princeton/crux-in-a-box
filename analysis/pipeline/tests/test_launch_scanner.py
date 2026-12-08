"""Exercise the scanner launcher without reading Terraform state or calling AWS."""

import json
from unittest.mock import Mock

import pytest
from analysis import launch_scanner

CONFIG = {
    "scanner_task_definition": "scanner:3",
    "task_definition": "pipeline:5",
    "region": "us-east-1",
    "cluster": "test-cluster",
    "subnet": "test-subnet",
    "security_group": "test-security-group",
    "log_group": "/ecs/test",
    "bucket": "test-artifacts",
}
SCOPE = ["--run-slug", "example", "--snapshot", "test-snapshot"]


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> tuple[Mock, Mock]:
    """Intercept Terraform and AWS before exercising any launcher code.

    :param monkeypatch: Fixture used to replace external calls.
    :returns: The Terraform subprocess and ECS client mocks.
    """
    output = Mock(return_value=Mock(stdout=json.dumps(CONFIG)))
    ecs = Mock()
    ecs.return_value.run_task.return_value = {"tasks": [{"taskArn": "test-task"}]}
    monkeypatch.setattr(launch_scanner.subprocess, "run", output)
    monkeypatch.setattr(launch_scanner.boto3, "client", ecs)
    return output, ecs


@pytest.mark.parametrize(
    ("stage", "flags"),
    [
        ("plan", ["--catalog-run", "tabpfn"]),
        ("submit", ["--allow-log-egress", "--max-items", "15"]),
        ("poll", []),
        ("export", []),
    ],
)
def test_launch_forwards_only_worker_arguments(
    services: tuple[Mock, Mock], capsys: pytest.CaptureFixture[str], stage: str, flags: list[str]
) -> None:
    """Use the dedicated task definition and preserve the validated worker arguments.

    :param services: Terraform and ECS mocks.
    :param capsys: Fixture capturing the operator's launch receipt.
    :param stage: Scanner stage to launch.
    :param flags: Stage-specific worker options.
    """
    output, ecs = services
    command = [stage, *SCOPE, *flags]
    launch_scanner.main([*command, "--launch-id", "launch-1"])
    assert output.call_args.args[0][-3:] == ["output", "-json", "configuration"]
    ecs.assert_called_once_with("ecs", region_name="us-east-1")
    request = ecs.return_value.run_task.call_args.kwargs
    assert request["taskDefinition"] == CONFIG["scanner_task_definition"]
    assert request["launchType"] == "FARGATE" and request["count"] == 1
    assert request["overrides"] == {"containerOverrides": [{"name": "scanner", "command": ["scanner", *command]}]}
    assert json.loads(capsys.readouterr().out) == {
        "task_arn": "test-task",
        "cluster": "test-cluster",
        "log_group": "/ecs/test",
        "artifacts": "s3://test-artifacts/runs/example/test-snapshot/scanner/v1/",
    }


def test_launch_id_is_stable_for_retry_but_distinct_for_another_poll(services: tuple[Mock, Mock]) -> None:
    """Map identical retries to one ECS token and fresh operator launches to another.

    :param services: Terraform and ECS mocks.
    """
    _, ecs = services
    for launch_id in ("poll-a", "poll-a", "poll-b"):
        launch_scanner.main(["poll", *SCOPE, f"--launch-id={launch_id}"])
    requests = [call.kwargs for call in ecs.return_value.run_task.call_args_list]
    assert requests[0] == requests[1]
    assert len(requests[0]["clientToken"]) == 64
    assert requests[0]["clientToken"] != requests[2]["clientToken"]


@pytest.mark.parametrize("flags", [[], ["--launch-id", "bad/id"], ["--launch-id=a", "--launch-id=b"]])
def test_invalid_launch_id_never_reads_state_or_calls_ecs(services: tuple[Mock, Mock], flags: list[str]) -> None:
    """Reject absent, malformed, and duplicate launch IDs before external I/O.

    :param services: Terraform and ECS mocks.
    :param flags: Missing or invalid launch options.
    """
    output, ecs = services
    with pytest.raises(SystemExit):
        launch_scanner.main(["poll", *SCOPE, *flags])
    output.assert_not_called()
    ecs.assert_not_called()


def test_missing_scanner_definition_never_uses_pipeline_task(services: tuple[Mock, Mock]) -> None:
    """Fail before ECS if the dedicated scanner task has not been provisioned.

    :param services: Terraform and ECS mocks.
    """
    output, ecs = services
    output.return_value.stdout = json.dumps({**CONFIG, "scanner_task_definition": None})
    with pytest.raises(RuntimeError, match="configuration.scanner_task_definition"):
        launch_scanner.main(["poll", *SCOPE, "--launch-id=a"])
    ecs.assert_not_called()


def test_missing_submit_egress_flag_never_launches_task(services: tuple[Mock, Mock]) -> None:
    """Apply the worker's log egress gate before operator-side external I/O.

    :param services: Terraform and ECS mocks.
    """
    output, ecs = services
    with pytest.raises(SystemExit):
        launch_scanner.main(["submit", *SCOPE, "--launch-id=a"])
    output.assert_not_called()
    ecs.assert_not_called()


def test_ecs_rejection_does_not_print_a_launch_receipt(
    services: tuple[Mock, Mock], capsys: pytest.CaptureFixture[str]
) -> None:
    """Surface an unconfirmed task without printing the gateway failure payload.

    :param services: Terraform and ECS mocks.
    :param capsys: Fixture capturing the operator's launch receipt.
    """
    _, ecs = services
    ecs.return_value.run_task.return_value = {"tasks": [], "failures": [{"reason": "fixture failure"}]}
    with pytest.raises(RuntimeError, match="did not confirm exactly one scanner task"):
        launch_scanner.main(["poll", *SCOPE, "--launch-id=a"])
    assert not capsys.readouterr().out
