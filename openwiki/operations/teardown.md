---
type: operation
title: "Tear down a Run"
description: "Preserve the results and remove the resources owned by one Run."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-381e1cb6a5e12e69f35713bb
    resource: repo://devops/ec2-control/configure-control.sh
  - id: openwiki-source-d38f57e40113a320798f27f4
    resource: repo://devops/ec2-control/placeholders-control.txt.example
  - id: openwiki-source-f62bb0aa9948d38257978d1b
    resource: repo://devops/ec2-workspaces/placeholders-base.txt.example
  - id: openwiki-source-752ec192b90fbecd5bf0c4d2
    resource: repo://devops/ec2-workspaces/provision-workspace-aws-resources.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
  - id: openwiki-source-30871756c61a8a52f28cd065
    resource: repo://devops/ec2-workspaces/teardown-workspace-aws-resources.sh
  - id: openwiki-source-1cb6733bc087c3b718307532
    resource: repo://monitoring/service/collection.py
  - id: openwiki-source-89c9e3c0072003cd9f06d775
    resource: repo://monitoring/service/workspace_copy.py
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

Copy the results you want to keep before terminating the Box. For SDK Runs, preserve `/srv/crux-run/run-harness/workspace` and `/srv/crux-run/state`. If relying on monitoring, confirm that the private workspace archive was uploaded. The root disk is deleted on instance termination.

From `devops/ec2-workspaces` on the Invoker, run the [teardown script](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-workspaces/teardown-workspace-aws-resources.sh) with the per-Run config:

```sh
./teardown-workspace-aws-resources.sh CONFIG_FILE
```

Verify the region, profile, instance and slug shown. Type the slug to confirm. The script terminates the Run instance, releases its Run-owned Elastic IP when present and removes the local SSH alias. A configured Elastic IP override is retained for reuse. The shared security group, key pair, IAM profile, system secret, AgentRQ controller and AgentRQ workspace survive a single Run teardown.

**Before upgrading the shared controller**, drain active gateways between turns and stop the controller before taking its backup. Save the running image and systemd unit with a snapshot of the private volume. Rollback requires the matching image and database, including credentials and certificates. This pairing is recorded in the [controller configuration](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-control/placeholders-control.txt.example).
