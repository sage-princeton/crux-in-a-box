---
type: operations task
title: Deploy a Run box from the Invoker
description: Prepare an ACP or SDK Run box from the Invoker, including preflight, per-run config and secrets, staging, and the handoff between readiness and starting work.
tags: [deployment, run-box, invoker, acp, sdk]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:36:15.080Z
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
generated: { by: "codex", at: "2026-11-30T22:36:15.080Z" }
---

# Deploy a Run box from the Invoker

From the Invoker, deploy in `devops/ec2-workspaces`; the Box is the EC2 run host, and ACP Boxes also depend on the shared AgentRQ controller.

```mermaid
flowchart TD
  A["Invoker runs make-new-workspace.sh"] --> B["preflight base config, secrets, AWS, controller"]
  B --> C{"selected scaffold"}
  C -->|"codex or claude"| D["mint AgentRQ workspace on controller"]
  C -->|"openai-agents"| E["skip AgentRQ"]
  D --> F["write per-run config and secrets"]
  E --> F
  F --> G["provision Box and stage drop-in"]
  G --> H{"readiness boundary"}
  H -->|"ACP"| I["gateway active, send task from AgentRQ"]
  H -->|"SDK"| J["service installed, operator starts later"]
```

Once work begins, follow [observe and recover](observe-and-recover.md).

Copy `placeholders-base.txt.example` to `placeholders-base.txt` and leave `RUN_SLUG` out, because the wrapper appends it per Box. Keep provider keys in `run-secrets-base.json`, not in Git, and upload shared Langfuse credentials once to SSM with `./provision-workspace-aws-resources.sh --put-system-secrets run-system-secrets.json placeholders-base.txt`. The wrapper also checks `jq`, `ssh`, `python3`, `aws`, `curl`, AWS auth, the EC2 key pair, `/crux/system/env`, `crux-system-profile`, and `crux-run-sg` before minting anything ([source](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/devops/ec2-workspaces/make-new-workspace.sh#L66-L155)).

Run the wrapper from `devops/ec2-workspaces` on the Invoker.

```bash
./make-new-workspace.sh <slug> [--description TEXT] [--base-config FILE] [--base-secrets FILE]
```

Use only letters, digits, and hyphens in the slug. `codex` and `claude` use the ACP scaffold, so the Invoker creates an AgentRQ workspace on the controller and stores its id and token only in the per-run secrets file. `openai-agents` uses the SDK scaffold and no AgentRQ workspace.

`DROP_IN_PATH` is a repo-relative committed template staged from `HEAD` to `/srv/crux-run/run-harness`; optional `WORKSPACE_DIR` overlays a private local directory onto `run-harness/workspace/` without requiring secrets or private inputs to be committed ([source](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/devops/ec2-workspaces/agent-config.sh#L147-L184), [source](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/devops/ec2-workspaces/provision-workspace-aws-resources.sh#L536-L584)).

Provisioning prints `✓ Run box ready`; the wrapper then prints `'<slug>' is up`, agent settings, config and secrets filenames, and the teardown command. ACP readiness means `crux-acp-gateway.service` is active and connected for AgentRQ work. SDK readiness means `crux-sdk-run.service` is installed but stopped; resolve the drop-in placeholders/private inputs, then start it with `ssh <slug> 'sudo systemctl start crux-sdk-run'`.
