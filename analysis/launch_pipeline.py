"""Launch an on-demand AWS pipeline task from Terraform outputs."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import boto3

from analysis.pipeline.__main__ import identifier


def main() -> None:
    """Submit an idempotently named task and print its ARN and artifact location.

    :raises RuntimeError: ECS rejects the task launch.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["export", "dedupe", "all", "enrich"])
    parser.add_argument("--run-slug", required=True, type=identifier)
    parser.add_argument("--snapshot", required=True, type=identifier)
    parser.add_argument("--from-time", default="2020-01-01T00:00:00Z")
    parser.add_argument("--to-time")
    args = parser.parse_args()
    if args.stage != "enrich" and not args.to_time:
        parser.error("--to-time is required unless running enrich")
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
    if args.stage == "enrich":
        task_definition = config.get("enrichment_task_definition")
        if not task_definition:
            raise RuntimeError("Deploy the Silver v2 task definition before launching enrich")
        bucket = config["silver_v2_bucket"]
    else:
        task_definition = config["task_definition"]
        bucket = config["bucket"]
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
                "artifacts": f"s3://{bucket}/runs/{args.run_slug}/{args.snapshot}/",
            }
        )
    )


if __name__ == "__main__":
    main()
