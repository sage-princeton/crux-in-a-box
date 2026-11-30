---
type: architecture
title: Run lifecycle
description: Where a Run executes, where its state persists, and how monitoring observes it.
tags: [architecture, sdk, acp]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:36:45.953Z
sources:
  - id: openwiki-source-381e1cb6a5e12e69f35713bb
    resource: repo://devops/ec2-control/configure-control.sh
  - id: openwiki-source-d38f57e40113a320798f27f4
    resource: repo://devops/ec2-control/placeholders-control.txt.example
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
generated: { by: "codex", at: "2026-11-30T22:36:15.080Z" }
---


A Run executes on one Box. The Invoker provisions it. ACP also needs a shared AgentRQ controller to deliver work. The SDK runs its task directly on the Box.

```mermaid
flowchart TD
  Invoker["Invoker scripts"] --> Box["selected Run Box"]
  Invoker --> Controller["shared AgentRQ controller"]
  Box --> DropIn["/srv/crux-run/run-harness"]
  Box --> SDK["crux-sdk-run.service"]
  Box --> Gateway["crux-acp-gateway.service"]
  Gateway --> Controller
  SDK --> State["/srv/crux-run/state"]
  Box --> Langfuse["Langfuse environment equals run slug"]
  Monitor["monitoring worker"] --> Langfuse
  Monitor --> Archive["private workspace archive"]
```

[Agent configuration](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/devops/ec2-workspaces/agent-config.sh) selects the scaffold: Codex and Claude use ACP and require AgentRQ; `openai-agents` uses the SDK scaffold and needs no AgentRQ workspace. For ACP, [`make-new-workspace.sh`](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/devops/ec2-workspaces/make-new-workspace.sh) creates an AgentRQ workspace on the control box before provisioning the Run Box. The ACP scaffold writes `/srv/crux-run/.mcp.json`, stores the workspace token there, and launches `crux-acp-gateway.service` from `/srv/crux-run`, so ACP recovery includes the gateway, workspace credentials, and controller reachability.

The controller retains its SQLite database on the private volume mounted at `/srv/agentrq`. One Run can end while the controller continues serving the others. See [controller backup and rollback](../operations/teardown.md).

For SDK, provisioning stages `/srv/crux-run/run-harness` and root-owned `/opt/crux-sdk-scaffold`, installs but does not start `crux-sdk-run.service`, then the service runs `python -m crux_scaffold run --drop-in /srv/crux-run/run-harness --state-dir /srv/crux-run/state`. The SDK composition root builds runtime, tools, gates, resources, coding agents, and loop from registries; the loop saves `state.json` after each completed iteration, so a killed iteration reruns but saved loop state survives restart.

Langfuse uses the run slug as environment. Monitoring inventories EC2, maps unique EC2 `Name` tags to Langfuse environments, collects observations, and asks SSM to upload a whole `/srv/crux-run` archive to private S3; it never controls execution. Teardown is per Run Box: terminate the instance and release its owned Elastic IP, while keeping the controller, AgentRQ workspace, shared security group, key pair, IAM profile, and `/crux/system/env`. Continue with [deploy](../operations/deploy.md), [observe and recover](../operations/observe-and-recover.md), or [teardown](../operations/teardown.md).
