---
type: architecture
title: "Run Lifecycle"
description: "Follow the choices shared by SDK and ACP Runs."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-752ec192b90fbecd5bf0c4d2
    resource: repo://devops/ec2-workspaces/provision-workspace-aws-resources.sh
  - id: openwiki-source-75940bf53e33552d739e0218
    resource: repo://devops/ec2-workspaces/scaffolds/acp.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

The Invoker is the operator’s machine. It validates the configuration and secrets, selects a scaffold, then provisions the Run Box. Both scaffolds stage a committed task harness under `/srv/crux-run/run-harness`. A private workspace overlay can supply inputs that stay outside Git. The [provisioner](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/provision-workspace-aws-resources.sh) owns that transfer.

| Decision | SDK | ACP |
| --- | --- | --- |
| Who assigns work? | The drop-in supplies phases, prompts and completion checks. | The shared AgentRQ controller assigns work to the connected gateway. |
| What starts after provisioning? | The operator starts `crux-sdk-run` when the inputs are ready. | Provisioning starts `crux-acp-gateway` and checks its readiness. |
| Where do I look for progress? | Saved loop state and workspace files on the Box, plus SDK observations. | Controller task state, gateway journal and the agent’s traces. |

[Follow an SDK Run](lifecycle/sdk.md) or [follow an ACP Run](lifecycle/acp.md). To operate either scaffold, use the [deployment](../operations/deploy.md) and [teardown](../operations/teardown.md) guides.
