---
type: operation
title: "Deploy a Run"
description: "Provision the Run Box and start the chosen scaffold."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-188d908e48846426c38938d7
    resource: repo://devops/ec2-workspaces/make-new-workspace.sh
  - id: openwiki-source-752ec192b90fbecd5bf0c4d2
    resource: repo://devops/ec2-workspaces/provision-workspace-aws-resources.sh
  - id: openwiki-source-75940bf53e33552d739e0218
    resource: repo://devops/ec2-workspaces/scaffolds/acp.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

On the Invoker, prepare the [base configuration](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/placeholders-base.txt.example) in `devops/ec2-workspaces`. Set an authenticated `AWS_PROFILE`, region, chosen scaffold and committed drop-in path. Leave `RUN_SLUG` out of the base file. Keep provider credentials in `run-secrets-base.json`. For ACP, a reachable [AgentRQ controller](https://github.com/sage-princeton/crux-in-a-box/tree/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-control) must already be available.

From `devops/ec2-workspaces`, run the [workspace provisioner](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/make-new-workspace.sh) with a unique slug, for example:

```sh
./make-new-workspace.sh trial-1
```

It checks the shared prerequisites before launching the Box. ACP also creates an AgentRQ workspace. The provisioner stages the harness, installs software and configures the selected service. Look for `'trial-1' is up` and the SSH alias and teardown instructions in the output.

- **SDK.** After resolving the installed inputs, run `ssh trial-1 'sudo systemctl start crux-sdk-run'`. Check the journal and the first saved iteration to confirm the Run has begun.
- **ACP.** The gateway starts during configuration. Check its connection to the workspace and send work through AgentRQ.

Use [Manage an ongoing Run](observe-and-recover.md) to distinguish successful provisioning from task progress.

For a Run that restricts access to particular sources, [install and check its network policy](deploy/network-policy.md) before starting the service.
