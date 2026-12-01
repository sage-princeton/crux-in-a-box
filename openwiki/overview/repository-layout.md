---
type: overview
title: "Repository Layout and Key Files"
description: "Find the files responsible for a task, an SDK behavior, a Box or fleet monitoring."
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
  - id: openwiki-source-6bd35a0f5cf66e4d79661cc0
    resource: repo://monitoring/service/worker.py
  - id: openwiki-source-d13cc597f06ecbf0b9805590
    resource: repo://monitoring/tracing/codex/live_trace/__init__.py
  - id: openwiki-source-b28a175bda9e80c75e84b316
    resource: repo://monitoring/tracing/codex/live_trace/cli.py
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

Start at the file that owns the decision you want to change.

| If you want to change… | Open first |
| --- | --- |
| What a particular SDK Run does | The drop-in’s [`scaffold.toml`](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml). It names the phase prompt, agents, allowed tools and gates. The adjacent `workspace/` holds the task’s working files. |
| How a valid SDK configuration becomes a running scaffold | [`scaffolds/sdk/crux_scaffold/scaffold.py`](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/scaffold.py) assembles components. [`loop.py`](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/loop.py) owns phase transitions and persisted progress. |
| Which machine gets created and what starts there | [`make-new-workspace.sh`](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-workspaces/make-new-workspace.sh) runs on the operator’s machine. The [SDK](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-workspaces/scaffolds/sdk.sh) and [ACP](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-workspaces/scaffolds/acp.sh) modules install different services on the Box. |
| What a fleet operator sees | [`monitoring/service/`](https://github.com/sage-princeton/crux-in-a-box/tree/f843955f0609d979ba7a107ec3f7c8beb862fffa/monitoring/service) collects and presents evidence. [`monitoring/tracing/`](https://github.com/sage-princeton/crux-in-a-box/tree/f843955f0609d979ba7a107ec3f7c8beb862fffa/monitoring/tracing) contains the ACP trace exporters. |

For a working path through these files, [try the sample](getting-started.md). For a change to phase completion, follow [Add a gate or extension](../configuration/extend.md).
