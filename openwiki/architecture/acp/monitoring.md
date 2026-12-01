---
type: architecture
title: "ACP monitoring"
description: "Read Codex and Claude observations in Langfuse."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-75940bf53e33552d739e0218
    resource: repo://devops/ec2-workspaces/scaffolds/acp.sh
  - id: openwiki-source-1cb6733bc087c3b718307532
    resource: repo://monitoring/service/collection.py
  - id: openwiki-source-6bd35a0f5cf66e4d79661cc0
    resource: repo://monitoring/service/worker.py
  - id: openwiki-source-a0c9db9295d0e1efb6f0194a
    resource: repo://monitoring/tracing/claude/langfuse_hook.py
  - id: openwiki-source-5ed824820b2453051088c0fc
    resource: repo://monitoring/tracing/codex/codex-flush-turns.py
  - id: openwiki-source-ef52abde11166268f9018f3d
    resource: repo://monitoring/tracing/codex/live_trace/codex.py
  - id: openwiki-source-767da6393bfbf47c7177ebf8
    resource: repo://monitoring/tracing/codex/live_trace/ledger.py
  - id: openwiki-source-ad807ed00be88bdc17f4c7cb
    resource: repo://monitoring/tracing/codex/live_trace/observations.py
  - id: openwiki-source-e19dfab8d8cff83d4507289f
    resource: repo://monitoring/tracing/codex/live_trace/pipeline.py
  - id: openwiki-source-17184a72066a4581af3d3764
    resource: repo://monitoring/tracing/codex/live_trace/sinks.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

Start with the agent platform and tracing mode selected in the [ACP scaffold](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-workspaces/scaffolds/acp.sh). The gateway’s journal records service activity. Codex or Claude supplies the transcript from which model and tool observations reach Langfuse.

| Platform and mode | Trace source and timing |
| --- | --- |
| Codex, `CODEX_TRACE_MODE=live` (default) | The [live exporter](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/monitoring/tracing/codex/live_trace/observations.py) reads session rollouts, emits observations for completed model responses and tools, and closes the turn root when the turn finishes or is finalized. A local ledger tracks accepted spans. |
| Codex, `stop-hook` | The configured tracing plugin exports at a Stop hook. The gateway’s flush path handles pending transcripts at its service boundaries. Check hook trust and whether the provisioning probe observed the hook. |
| Claude | A [standalone Stop hook](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/monitoring/tracing/claude/langfuse_hook.py) reads the Claude transcript and builds Langfuse trace and observation records. Its per-Run state records progress across hook invocations. |

```mermaid
flowchart TD
  A["ACP gateway run"] --> B{"Agent platform"}
  B --> C["Codex live exporter"]
  B --> D["Codex Stop hook and flush"]
  B --> E["Claude standalone Stop hook"]
  C --> F["Langfuse observations"]
  D --> F
  E --> F
  G["Workspace archive"] --> H["Monitoring collection"]
  F --> H
  H --> I["Status assessment"]
  H --> J["Incident assessment"]
  I --> K["Status page and Slack"]
  J --> L["Incident page and operator actions"]
```

In Codex live mode, the turn is an `AGENT` observation. Model steps (`GENERATION`) and tool calls (`TOOL`) are children of that turn. In Claude, the hook groups turns by the transcript session ID and nests each tool call under the assistant generation that issued it. Use the Run environment to find both. A quiet Stop-hook trace during an active turn can be expected. For Codex live mode, also check `crux-codex-live-trace`. When a task appears stalled, compare trace recency with controller task state and the gateway journal as described in [Manage an ongoing Run](../../operations/observe-and-recover.md).
