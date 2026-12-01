---
type: overview
title: "Overview"
description: "Find a starting point for using, operating or changing CRUX."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-f422e000d6a2f6114e8cec89
    resource: repo://devops/ec2-workspaces/agent-config.sh
  - id: openwiki-source-75940bf53e33552d739e0218
    resource: repo://devops/ec2-workspaces/scaffolds/acp.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

A CRUX Run executes a task on a dedicated Box. The [scaffold selection](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-workspaces/agent-config.sh) determines how it gets work. The SDK runs a task defined by a drop-in. ACP connects Codex or Claude to a shared AgentRQ controller that assigns work.

- **Trying CRUX locally?** [Getting Started](overview/getting-started.md) runs a sample SDK check without credentials or cloud resources. [Repository Layout and Key Files](overview/repository-layout.md) identifies where the sample, runtime and deployment scripts live.
- **Preparing a Run?** [Configure the drop-in](configuration/drop-in.md), [deploy the Box](operations/deploy.md), [manage ongoing work](operations/observe-and-recover.md), then [preserve results and tear down](operations/teardown.md).
- **Understanding behavior?** Start with the [Run Lifecycle](architecture/run-lifecycle.md). Follow the [SDK](architecture/lifecycle/sdk.md) for decisions made on the Box, or [ACP](architecture/lifecycle/acp.md) for decisions split between the Box and controller.
- **Changing the SDK?** [Add a gate or extension](configuration/extend.md) walks through the smoke-test completion gate and the interface for custom checks.
