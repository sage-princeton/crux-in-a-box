---
type: operations task
title: Deploy a Run box from the Invoker
description: How to prepare an ACP or SDK Run box from the Invoker, including base placeholders, secrets, AWS provisioning, staging, and the point where deployment stops before operator work begins.
tags: [deployment, run-box, invoker, acp, sdk]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:14:59.752Z
sources:
  - id: openwiki-source-f422e000d6a2f6114e8cec89
    resource: repo://devops/ec2-workspaces/agent-config.sh
  - id: openwiki-source-595942567f0e4a3e821dfdce
    resource: repo://devops/ec2-workspaces/configure-run.sh
  - id: openwiki-source-812445dbf5d79c01a7fca15b
    resource: repo://devops/ec2-workspaces/install-run.sh
  - id: openwiki-source-188d908e48846426c38938d7
    resource: repo://devops/ec2-workspaces/make-new-workspace.sh
  - id: openwiki-source-f62bb0aa9948d38257978d1b
    resource: repo://devops/ec2-workspaces/placeholders-base.txt.example
  - id: openwiki-source-752ec192b90fbecd5bf0c4d2
    resource: repo://devops/ec2-workspaces/provision-workspace-aws-resources.sh
  - id: openwiki-source-75940bf53e33552d739e0218
    resource: repo://devops/ec2-workspaces/scaffolds/acp.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
  - id: openwiki-source-5393285f59263de2a733ac97
    resource: repo://devops/ec2-workspaces/tests/test_agent_config.py
generated: { by: "openwiki/0.9.0", at: "2026-11-30T22:14:59.752Z" }
---

# Deploy a Run box from the Invoker

**Reader question:** How do I prepare an ACP or SDK Run from the Invoker, and what does deployment stop short of starting?

**Direct answer:** From the Invoker, run the workspace provisioner in `devops/ec2-workspaces`; it creates per-run config and secrets, provisions the Box, installs software, stages the drop-in, and configures the selected scaffold. ACP deployment also starts the gateway readiness path; SDK deployment installs `crux-sdk-run.service` but leaves it stopped until an operator resolves drop-in placeholders and starts work.

```mermaid
flowchart TD
  A["Invoker runs make-new-workspace.sh slug"] --> B["validate base placeholders and secrets"]
  B --> C{"scaffold needs AgentRQ"}
  C -->|ACP| D["mint AgentRQ workspace on control box"]
  C -->|SDK| E["skip AgentRQ workspace"]
  D --> F["write per-box config and secrets"]
  E --> F
  F --> G["provision EC2 Box and stage drop-in"]
  G --> H{"scaffold"}
  H -->|ACP| I["configure and start crux-acp-gateway"]
  H -->|SDK| J["install crux-sdk-run but do not start"]
```

This is the Invoker-to-Box deployment path; task execution and recovery are separate concerns covered in [observe and recover](observe-and-recover.md).

**Prerequisites.** In `devops/ec2-workspaces`, copy `placeholders-base.txt.example` to `placeholders-base.txt` and omit `RUN_SLUG`; the script appends it per Box. Put the selected provider key in `run-secrets-base.json`, upload shared Langfuse system secrets once with `./provision-workspace-aws-resources.sh --put-system-secrets run-system-secrets.json placeholders-base.txt`, and ensure AWS auth, `jq`, `ssh`, `python3`, `aws`, `curl`, the EC2 key pair, `crux-system-profile`, `/crux/system/env`, and `crux-run-sg` are present.

**Command.** From `devops/ec2-workspaces` on the Invoker:

```bash
./make-new-workspace.sh <slug> [--description TEXT] [--base-config FILE] [--base-secrets FILE]
```

The slug must contain only letters, digits, and hyphens. ACP platforms (`codex`, `claude`) use the shared AgentRQ controller: the Invoker first mints a workspace over SSH to the control box, then stores `AGENTRQ_WORKSPACE_ID` and token only in the per-run secrets file. SDK (`openai-agents`) uses no AgentRQ workspace.

Deployment then calls `provision-workspace-aws-resources.sh --secrets <json> <config>`, launches or reuses the EC2 Box, writes the local SSH alias, stages the committed drop-in at `/srv/crux-run/run-harness`, optionally stages `WORKSPACE_DIR`, installs common and scaffold software, copies per-run secrets to `/tmp/crux-run-secrets.json`, and deletes them after configuration.

**Success signal.** A successful provision prints `✓ Run box ready`; `make-new-workspace.sh` then prints `'<slug>' is up` plus the config, secrets, logs command, and teardown command. For ACP, the Box should already have an active `crux-acp-gateway.service` connected to the controller; send work from AgentRQ. For SDK, the service is installed but not started: read the drop-in’s `OPERATOR_GUIDE.md`, resolve placeholders, then run `ssh <slug> 'sudo systemctl start crux-sdk-run'`.
