---
type: operations task
title: Tear down one Run without losing shared state
description: Preserve Run results, identify Run-owned versus shared CRUX resources, and safely remove one AWS workspace without deleting controller or AgentRQ state.
tags: [operations, teardown, run-box, aws]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:36:15.080Z
sources:
  - id: openwiki-source-381e1cb6a5e12e69f35713bb
    resource: repo://devops/ec2-control/configure-control.sh
  - id: openwiki-source-ce11b7adf4ee712c861d04d9
    resource: repo://devops/ec2-control/make-control-box.sh
  - id: openwiki-source-d38f57e40113a320798f27f4
    resource: repo://devops/ec2-control/placeholders-control.txt.example
  - id: openwiki-source-f62bb0aa9948d38257978d1b
    resource: repo://devops/ec2-workspaces/placeholders-base.txt.example
  - id: openwiki-source-752ec192b90fbecd5bf0c4d2
    resource: repo://devops/ec2-workspaces/provision-workspace-aws-resources.sh
  - id: openwiki-source-30871756c61a8a52f28cd065
    resource: repo://devops/ec2-workspaces/teardown-workspace-aws-resources.sh
  - id: openwiki-source-1cb6733bc087c3b718307532
    resource: repo://monitoring/service/collection.py
  - id: openwiki-source-89c9e3c0072003cd9f06d775
    resource: repo://monitoring/service/workspace_copy.py
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
generated: { by: "codex", at: "2026-11-30T22:36:15.080Z" }
---

# Tear down one Run without losing shared state

Preserve results first, then tear down only the Run box. For SDK Runs, copy or verify `/srv/crux-run/run-harness/workspace` and `/srv/crux-run/state/state.json`; if review depends on monitoring, confirm the workspace/archive collection has already uploaded the private S3 archive. The root EBS volume is created with `DeleteOnTermination=true`, so terminating the instance removes local state permanently.

From `devops/ec2-workspaces` on the Invoker, run the current [teardown script](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/devops/ec2-workspaces/teardown-workspace-aws-resources.sh):

```bash
./teardown-workspace-aws-resources.sh CONFIG_FILE [--yes]
```

Use the per-Run config with the intended `AWS_REGION`, `RUN_SLUG` and explicit `AWS_PROFILE`. Without `--yes` or `-y`, the script prints what it will delete and what it will keep, then requires you to type the slug exactly. A mismatch exits before deletion.

```mermaid
flowchart TD
  A["preserve workspace and state"] --> B["run teardown with config"]
  B --> C{"yes flag or slug confirmed"}
  C -->|"no"| D["exit without deletion"]
  C -->|"yes"| E["terminate Run instance"]
  E --> F["delete root volume"]
  F --> G{"Elastic IP override set"}
  G -->|"yes"| H["keep override allocation"]
  G -->|"no"| I["release Run tagged allocation"]
  H --> J["remove legacy SSM and SSH alias"]
  I --> J
```


Teardown removes the EC2 instance tagged `Name=$RUN_SLUG`, its root volume, a non-override Run-tagged Elastic IP, the local `~/.ssh/config` Host block, and legacy `/crux/run/<slug>/env` SSM parameters from pre-scp-secrets boxes. If `ELASTIC_IP_ADDRESS` is set, teardown leaves that allocation in place for reuse and relies on instance termination to disassociate it.

The shared security group, key pair, IAM profile, system secret and AgentRQ controller and workspaces survive teardown.

## Back up the shared controller before an upgrade

Drain the gateways between turns and stop the controller before taking its backup. Save the running image and systemd unit together with a snapshot of the private AgentRQ volume. Rollback requires that matching image and database, including its credentials and certificates. See the [controller configuration](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/devops/ec2-control/placeholders-control.txt.example#L22-L27). See [deploy](deploy.md) and [observe and recover](observe-and-recover.md) for surrounding operations.
