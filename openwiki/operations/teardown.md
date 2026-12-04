---
type: operation
title: "Tear down a Run"
description: "Preserve the results and remove the resources owned by one Run."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-d38f57e40113a320798f27f4
    resource: repo://devops/ec2-control/placeholders-control.txt.example
  - id: openwiki-source-30871756c61a8a52f28cd065
    resource: repo://devops/ec2-workspaces/teardown-workspace-aws-resources.sh
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

Copy the results you want to keep before terminating the Box. For SDK Runs, preserve `/srv/crux-run/run-harness/workspace` and `/srv/crux-run/state`. [Copy, upload and verify an archive](teardown/archive-and-verify.md) while the Box and its results are still available. The root disk is deleted on instance termination.

## Terminate the Box

From `devops/ec2-workspaces` on the Invoker, run the [teardown script](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/teardown-workspace-aws-resources.sh) with the per-Run config:

```sh
./teardown-workspace-aws-resources.sh CONFIG_FILE
```

Verify the region, profile, instance and slug shown. Type the slug to confirm. The script terminates the Run instance, releases its Run-owned Elastic IP when present and removes the local SSH alias. A configured Elastic IP override is retained for reuse. The shared security group, key pair, IAM profile, system secret, AgentRQ controller and AgentRQ workspace survive a single Run teardown.

**Before upgrading the shared controller**, drain active gateways between turns and stop the controller before taking its backup. Save the running image and systemd unit with a snapshot of the private volume. Rollback requires the matching image and database, including credentials and certificates. This pairing is recorded in the [controller configuration](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-control/placeholders-control.txt.example).
