---
type: overview
title: "Overview"
description: "Find a starting point for using, operating or changing CRUX."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-f422e000d6a2f6114e8cec89
    resource: repo://devops/ec2-workspaces/agent-config.sh
  - id: openwiki-source-75940bf53e33552d739e0218
    resource: repo://devops/ec2-workspaces/scaffolds/acp.sh
  - id: openwiki-source-2f1ac5ec6f3d302c57fc15e1
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

A CRUX Run gives an agent a task and a dedicated machine, called a Box, on which to do it. The [scaffold selection](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/agent-config.sh) determines how it gets work. With the Agents SDK, a drop-in directory supplies the task and its files. The Agent Client Protocol (ACP) connects Codex or Claude to a shared AgentRQ controller that assigns work.

- **Trying CRUX locally?** [Getting Started](overview/getting-started.md) runs a sample SDK check without credentials or cloud resources. [Repository Layout and Key Files](overview/repository-layout.md) identifies where the sample, runtime and deployment scripts live.
- **Preparing a Run?** [Configure the drop-in](configuration/drop-in.md), [deploy the Box](operations/deploy.md), [manage ongoing work](operations/observe-and-recover.md), then [preserve results and tear down](operations/teardown.md).
- **Understanding behavior?** Start with the [Run Lifecycle](architecture/run-lifecycle.md). Follow the [SDK](architecture/lifecycle/sdk.md) for decisions made on the Box, or [ACP](architecture/lifecycle/acp.md) for decisions split between the Box and controller.
- **Changing the SDK?** [Add a gate or extension](configuration/extend.md) walks through the smoke-test completion gate and the interface for custom checks.
