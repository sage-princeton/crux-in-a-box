"""Launch an on-demand scanner stage on Fargate using Terraform outputs."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import boto3

TERRAFORM = Path(__file__).with_name("terraform")
REQUIRED_CONFIGURATION = (
    "scanner_task_definition",
    "region",
    "cluster",
    "subnet",
    "security_group",
    "log_group",
    "bucket",
)


def _configuration() -> dict[str, str]:
    """Read only the nonsecret deployment settings required to submit a scanner task.

    :returns: Scanner task definition and shared cluster, networking, and artifact settings.
    :raises RuntimeError: Terraform output is missing, unreadable, or incomplete.
    """
    try:
        output = subprocess.run(
            ["terraform", f"-chdir={TERRAFORM}", "output", "-json", "configuration"],
            check=True,
            capture_output=True,
            text=True,
        )
        value = json.loads(output.stdout)
    except (OSError, subprocess.CalledProcessError, ValueError):
        raise RuntimeError("Cannot read Terraform scanner configuration; check the Terraform state") from None
    if not isinstance(value, dict):
        raise RuntimeError("Terraform configuration must be an object")
    config = {}
    for key in REQUIRED_CONFIGURATION:
        setting = value.get(key)
        if not isinstance(setting, str) or not setting.strip():
            raise RuntimeError(f"Missing Terraform configuration.{key}; provision the scanner task before launching")
        config[key] = setting
    return config


def main(argv: list[str] | None = None) -> None:
    """Validate worker arguments and launch exactly one scanner task.

    :param argv: Operator arguments; default to the command line.
    :raises RuntimeError: Terraform configuration is unusable or ECS does not confirm exactly one task.
    """
    from analysis.pipeline.scanner_aws import parse_args

    launch = argparse.ArgumentParser(add_help=False, allow_abbrev=False, description=__doc__)
    launch.add_argument("--launch-id", action="append", metavar="ID")
    options, command = launch.parse_known_args(sys.argv[1:] if argv is None else argv)
    if "--help" in command or "-h" in command:
        print("Launcher option: --launch-id ID (required; reuse only for an identical ECS retry)")
        parse_args(command)
        return
    if (
        not options.launch_id
        or len(options.launch_id) != 1
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", options.launch_id[0])
    ):
        launch.error("provide one --launch-id (1–80 letters, digits, underscores, dots, or hyphens)")
    args = parse_args(command)
    config = _configuration()
    # ECS scopes client tokens to a cluster. Reusing an ID with changed request parameters
    # is a conflict during ECS's idempotency window, rather than a second task.
    token = hashlib.sha256(f"crux-scanner:{options.launch_id[0]}".encode()).hexdigest()
    result = boto3.client("ecs", region_name=config["region"]).run_task(
        cluster=config["cluster"],
        taskDefinition=config["scanner_task_definition"],
        launchType="FARGATE",
        clientToken=token,
        count=1,
        networkConfiguration={
            "awsvpcConfiguration": {
                "subnets": [config["subnet"]],
                "securityGroups": [config["security_group"]],
                "assignPublicIp": "ENABLED",
            }
        },
        overrides={"containerOverrides": [{"name": "scanner", "command": ["scanner", *command]}]},
    )
    tasks = result.get("tasks", [])
    if result.get("failures") or len(tasks) != 1 or not tasks[0].get("taskArn"):
        raise RuntimeError("ECS did not confirm exactly one scanner task")
    print(
        json.dumps(
            {
                "task_arn": tasks[0]["taskArn"],
                "cluster": config["cluster"],
                "log_group": config["log_group"],
                "artifacts": f"s3://{config['bucket']}/runs/{args.run_slug}/{args.snapshot}/scanner/v1/",
            }
        )
    )


if __name__ == "__main__":
    main()
