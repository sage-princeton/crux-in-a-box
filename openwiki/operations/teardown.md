---
type: operations task
title: Tear down one Run without losing shared state
description: How to preserve Run results, distinguish Run-owned resources from shared CRUX infrastructure, and run the AWS workspace teardown safely.
tags: [operations, teardown, run-box, aws]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:14:59.752Z
sources:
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
generated: { by: "openwiki/0.9.0", at: "2026-11-30T22:14:59.752Z" }
---

# Tear down one Run without losing shared state

**Reader question:** How do I preserve results, identify what belongs to this Run, and tear down one Box without deleting shared state?

**Direct answer:** Preserve any needed workspace/state first, then run the teardown script with the Run config. It terminates only the Run Box and its per-Run attachments; it deliberately keeps the controller, shared AWS plumbing, system secrets, and AgentRQ workspace state.

## Command

From `devops/ec2-workspaces` on the Invoker:

```bash
./teardown-workspace-aws-resources.sh CONFIG_FILE [--yes]
```

`CONFIG_FILE` must set `AWS_REGION` and `RUN_SLUG`; `AWS_PROFILE` is optional. Without `--yes` or `-y`, the script prints the planned deletes and keeps, then requires you to type the slug exactly. A mismatch exits before deletion.

Before teardown, copy or verify archival of results you still need. For SDK Runs, the loop persists progress in `/srv/crux-run/state/state.json` and uses `/srv/crux-run/run-harness/workspace`; monitoring workspace collection archives `/srv/crux-run` when present, including dotfiles and binaries, to private S3 before deriving bounded excerpts. Once the instance is terminated, that collection path is gone.

```mermaid
flowchart TD
  A["run teardown with config"] --> B["show instance, Elastic IP, SSH alias, kept shared resources"]
  B --> C{"--yes or typed slug matches"}
  C -->|no| D["exit without deletion"]
  C -->|yes| E["terminate Run instance"]
  E --> F["root volume deleted by DeleteOnTermination"]
  F --> G{"Elastic IP override set"}
  G -->|yes| H["keep allocated Elastic IP"]
  G -->|no| I["release Run-tagged Elastic IP"]
  H --> J["delete legacy SSM param and SSH alias"]
  I --> J
```

This teardown decision tree is implemented by `teardown-workspace-aws-resources.sh`.

**Removed when present:** the EC2 instance tagged `Name=$RUN_SLUG`, its root EBS volume, a Run-tagged Elastic IP allocation, `~/.ssh/config` host block for the slug, and legacy `/crux/run/<slug>/env` SSM parameters from pre-scp-secrets boxes.

**Intentionally kept:** `crux-run-sg`, the shared key pair, `crux-system-role`/profile, `/crux/system/env`, the AgentRQ control box, and any AgentRQ workspace/controller data. If `ELASTIC_IP_ADDRESS` is set in the config, teardown only relies on instance termination to disassociate that address and never releases the allocation, because it is treated as reusable across workspaces.
