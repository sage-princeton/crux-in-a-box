---
type: architecture
title: "ACP monitoring"
description: "Read Codex and Claude observations in Langfuse."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-75940bf53e33552d739e0218
    resource: repo://devops/ec2-workspaces/scaffolds/acp.sh
  - id: openwiki-source-a0c9db9295d0e1efb6f0194a
    resource: repo://monitoring/tracing/claude/langfuse_hook.py
  - id: openwiki-source-ad807ed00be88bdc17f4c7cb
    resource: repo://monitoring/tracing/codex/live_trace/observations.py
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

Start with the agent platform and tracing mode selected in the [ACP scaffold](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/scaffolds/acp.sh). The gateway’s journal records service activity. Codex or Claude supplies the transcript from which model and tool observations reach Langfuse.

## Choose the exporter for the agent

| Platform and mode | Trace source and timing |
| --- | --- |
| Codex, `CODEX_TRACE_MODE=live` (default) | The [live exporter](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/monitoring/tracing/codex/live_trace/observations.py) reads session rollouts, emits observations for completed model responses and tools, and closes the turn root when the turn finishes or is finalized. A local ledger tracks accepted spans. |
| Codex, `stop-hook` | The configured tracing plugin exports at a Stop hook. The gateway’s flush path handles pending transcripts at its service boundaries. Check hook trust and whether the provisioning probe observed the hook. |
| Claude | A [standalone Stop hook](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/monitoring/tracing/claude/langfuse_hook.py) reads the Claude transcript and builds Langfuse trace and observation records. Its per-Run state records progress across hook invocations. |

## Read a turn in Langfuse

In Codex live mode, the turn is an `AGENT` observation. Model steps (`GENERATION`) and tool calls (`TOOL`) are children of that turn. In Claude, the hook groups turns by the transcript session ID and nests each tool call under the assistant generation that issued it. Use the Run environment to find both. A quiet Stop-hook trace during an active turn can be expected. For Codex live mode, also check `crux-codex-live-trace`. When a task appears stalled, compare trace recency with controller task state and the gateway journal as described in [Manage an ongoing Run](../../operations/observe-and-recover.md).
