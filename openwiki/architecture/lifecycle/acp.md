---
type: architecture
title: "ACP Run lifecycle"
description: "Follow work from the shared controller to a Codex or Claude gateway."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-bfe86defe34bc06cf17057a8
    resource: repo://devops/ec2-control/bootstrap-workspace.sh
  - id: openwiki-source-381e1cb6a5e12e69f35713bb
    resource: repo://devops/ec2-control/configure-control.sh
  - id: openwiki-source-ce11b7adf4ee712c861d04d9
    resource: repo://devops/ec2-control/make-control-box.sh
  - id: openwiki-source-188d908e48846426c38938d7
    resource: repo://devops/ec2-workspaces/make-new-workspace.sh
  - id: openwiki-source-75940bf53e33552d739e0218
    resource: repo://devops/ec2-workspaces/scaffolds/acp.sh
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

Each ACP Run has a workspace on the shared AgentRQ controller and a gateway on its own Box. On the Invoker, [`make-new-workspace.sh`](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-workspaces/make-new-workspace.sh) creates the controller workspace and puts its ID and token in the per-Run secrets used to configure the Box.

The [ACP scaffold](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-workspaces/scaffolds/acp.sh) installs the selected agent and adapter, prepares the run directory and configures tracing. It creates `/srv/crux-run/.mcp.json` for the controller connection, starts `crux-acp-gateway.service` and checks that it is active. The gateway connects Codex or Claude to its assigned workspace. An active gateway is ready to receive tasks. Check the task on the controller to see whether work has actually begun.

If a Run stalls, [inspect the gateway and controller](../../operations/observe-and-recover.md) before restarting an active turn. [ACP monitoring](../acp/monitoring.md) describes where Codex and Claude send observations. Removing this Box leaves the shared controller and AgentRQ workspace in place.
