---
type: "Reference"
title: "Run lifecycle: control, execution, state, and observations"
openwiki_generated: true
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:14:59.752Z
sources:
  - id: openwiki-source-f422e000d6a2f6114e8cec89
    resource: repo://devops/ec2-workspaces/agent-config.sh
  - id: openwiki-source-595942567f0e4a3e821dfdce
    resource: repo://devops/ec2-workspaces/configure-run.sh
  - id: openwiki-source-188d908e48846426c38938d7
    resource: repo://devops/ec2-workspaces/make-new-workspace.sh
  - id: openwiki-source-752ec192b90fbecd5bf0c4d2
    resource: repo://devops/ec2-workspaces/provision-workspace-aws-resources.sh
  - id: openwiki-source-75940bf53e33552d739e0218
    resource: repo://devops/ec2-workspaces/scaffolds/acp.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
  - id: openwiki-source-30871756c61a8a52f28cd065
    resource: repo://devops/ec2-workspaces/teardown-workspace-aws-resources.sh
  - id: openwiki-source-1cb6733bc087c3b718307532
    resource: repo://monitoring/service/collection.py
  - id: openwiki-source-eefe27718048f87eb94216cf
    resource: repo://monitoring/service/fleet.py
  - id: openwiki-source-89c9e3c0072003cd9f06d775
    resource: repo://monitoring/service/workspace_copy.py
  - id: openwiki-source-0e22a0c472d5a91e3fdcf4d7
    resource: repo://scaffolds/sdk/crux_scaffold/components.py
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
generated: { by: "openwiki/0.9.0", at: "2026-11-30T22:14:59.752Z" }
---


# Run lifecycle: control, execution, state, and observations

**Reader question:** Who owns control, execution, durable state, and observations across SDK and ACP Runs?

**Direct answer:** The Invoker provisions one selected Box; ACP also uses a shared AgentRQ controller workspace, while SDK owns its loop state in the Box-local `--state-dir` and resumes from `state.json`.

```mermaid
flowchart TD
  Invoker["Invoker"] --> Provision["make-new-workspace and provision"]
  Provision --> Controller["shared AgentRQ controller"]
  Provision --> Box["selected Run Box"]
  Box --> DropIn["/srv/crux-run/run-harness"]
  Box --> ACP["ACP gateway service"]
  Box --> SDK["SDK scaffold service"]
  ACP --> Controller
  SDK --> State["/srv/crux-run/state/state.json"]
  Box --> Langfuse["Langfuse environment named by slug"]
  Monitor["monitoring worker"] --> Box
  Monitor --> Langfuse
  Monitor --> Archive["whole workspace archive"]
```

The Invoker’s deployment scripts choose the platform in `agent-config.sh`: Codex and Claude compose the `acp` scaffold and require `agentrq`, while `openai-agents` composes the `sdk` scaffold and needs no AgentRQ workspace. For ACP, `make-new-workspace.sh` mints an AgentRQ workspace on the shared control box before provisioning the EC2 Run box; the ACP scaffold writes `.mcp.json` with that workspace URL and starts `crux-acp-gateway.service`. For SDK, provisioning stages the drop-in at `/srv/crux-run/run-harness`, stages the root-owned scaffold at `/opt/crux-sdk-scaffold`, installs `crux-sdk-run.service`, and leaves it stopped until the operator resolves drop-in placeholders and starts it.

Inside the SDK service, `python -m crux_scaffold run --drop-in ... --state-dir /srv/crux-run/state` builds runtime, tools, gates, loop, resources, and coding agents from registries. Its loop persists `state.json` after each iteration and reloads it on restart, so an interrupted iteration may rerun but completed loop state survives service restarts.

Observation is passive and separate from execution. Run boxes publish traces to Langfuse using the Run slug as environment; the monitoring worker inventories EC2, maps unique EC2 `Name` tags to Langfuse environments, collects Langfuse observations, and asks SSM to upload a whole `/srv/crux-run` archive to private S3. Teardown is per Run: it terminates the selected Box and releases its owned Elastic IP, but keeps the controller, AgentRQ workspace, shared security group, key pair, IAM profile, and `/crux/system/env`. For commands, continue with [deploy](../operations/deploy.md), [observe and recover](../operations/observe-and-recover.md), or [teardown](../operations/teardown.md).

_The diagram shows control, execution, state, and observation ownership for one Run._
