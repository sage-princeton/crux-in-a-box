---
type: architecture
title: "Run Lifecycle"
description: "Follow the choices shared by SDK and ACP Runs."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-f422e000d6a2f6114e8cec89
    resource: repo://devops/ec2-workspaces/agent-config.sh
  - id: openwiki-source-188d908e48846426c38938d7
    resource: repo://devops/ec2-workspaces/make-new-workspace.sh
  - id: openwiki-source-752ec192b90fbecd5bf0c4d2
    resource: repo://devops/ec2-workspaces/provision-workspace-aws-resources.sh
  - id: openwiki-source-75940bf53e33552d739e0218
    resource: repo://devops/ec2-workspaces/scaffolds/acp.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

The Invoker is the operator’s machine. It validates the configuration and secrets, selects a scaffold, then provisions the Run Box. Both scaffolds stage a committed task harness under `/srv/crux-run/run-harness`. A private workspace overlay can supply inputs that stay outside Git. The [provisioner](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-workspaces/provision-workspace-aws-resources.sh) owns that transfer.

| Decision | SDK | ACP |
| --- | --- | --- |
| Who assigns work? | The drop-in supplies phases, prompts and completion checks. | The shared AgentRQ controller assigns work to the connected gateway. |
| What starts after provisioning? | The operator starts `crux-sdk-run` when the inputs are ready. | Provisioning starts `crux-acp-gateway` and checks its readiness. |
| Where do I look for progress? | Saved loop state and workspace files on the Box, plus SDK observations. | Controller task state, gateway journal and the agent’s traces. |

[Follow an SDK Run](lifecycle/sdk.md) or [follow an ACP Run](lifecycle/acp.md). To operate either scaffold, use the [deployment](../operations/deploy.md) and [teardown](../operations/teardown.md) guides.
