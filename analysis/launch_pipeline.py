"""Launch an on-demand AWS pipeline task from Terraform outputs."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import boto3

from analysis.pipeline.phase_cli import phase_arguments
from analysis.pipeline.silver_enrichment import enriched_database_key


def main() -> None:
    """Submit an idempotently named task and print its ARN and artifact location.

    :raises RuntimeError: ECS rejects the task launch.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    args = phase_arguments(parser)
    directory = Path(__file__).parent / "terraform"
    output = subprocess.run(
        ["terraform", f"-chdir={directory}", "output", "-json"], check=True, capture_output=True, text=True
    )
    config = json.loads(output.stdout)["configuration"]["value"]
    command = [
        args.stage,
        "--run-slug",
        args.run_slug,
        "--snapshot",
        args.snapshot,
    ]
    prefix = f"runs/{args.run_slug}/{args.snapshot}"
    if args.stage == "enrich":
        task_definition = config.get("enrichment_task_definition")
        if not task_definition:
            raise RuntimeError("Deploy the Silver v2 task definition before launching enrich")
        artifacts = f"s3://{config['silver_v2_bucket']}/{enriched_database_key(args.run_slug)}"
    else:
        task_definition = config["task_definition"]
        artifacts = f"s3://{config['bucket']}/{prefix}/"
        command += ["--from-time", args.from_time, "--to-time", args.to_time]
    token = hashlib.sha256(json.dumps([task_definition, command]).encode()).hexdigest()
    result = boto3.client("ecs", region_name=config["region"]).run_task(
        cluster=config["cluster"],
        taskDefinition=task_definition,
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
        overrides={"containerOverrides": [{"name": "pipeline", "command": command}]},
    )
    if result.get("failures") or len(result.get("tasks", [])) != 1:
        raise RuntimeError("ECS did not accept exactly one pipeline task")
    print(
        json.dumps(
            {
                "task_arn": result["tasks"][0]["taskArn"],
                "cluster": config["cluster"],
                "log_group": config["log_group"],
                "artifacts": artifacts,
            }
        )
    )


if __name__ == "__main__":
    main()
