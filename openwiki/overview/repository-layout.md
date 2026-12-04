---
type: overview
title: "Repository Layout and Key Files"
description: "Find the files responsible for a task, an SDK behavior, a Box or fleet monitoring."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
  - id: openwiki-source-2f1ac5ec6f3d302c57fc15e1
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

Start at the file that owns the decision you want to change.

| If you want to change… | Open first |
| --- | --- |
| What a particular SDK Run does | The drop-in’s [`scaffold.toml`](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml). It names the phase prompt, agents, allowed tools and gates. The adjacent `workspace/` holds the task’s working files. |
| How a valid SDK configuration becomes a running scaffold | [`scaffolds/sdk/crux_scaffold/scaffold.py`](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/scaffold.py) assembles components. [`loop.py`](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/loop.py) owns phase transitions and persisted progress. |
| Which machine gets created and what starts there | [`make-new-workspace.sh`](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/make-new-workspace.sh) runs on the operator’s machine. The [SDK](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/scaffolds/sdk.sh) and [ACP](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/scaffolds/acp.sh) modules install different services on the Box. |
| What a fleet operator sees | [`monitoring/service/`](https://github.com/sage-princeton/crux-in-a-box/tree/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/monitoring/service) collects and presents evidence. [`monitoring/tracing/`](https://github.com/sage-princeton/crux-in-a-box/tree/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/monitoring/tracing) contains the ACP trace exporters. |

For a working path through these files, [try the sample](getting-started.md). For a change to phase completion, follow [Add a gate or extension](../configuration/extend.md).
