---
type: architecture
title: "Context management"
description: "Choose what persists between turns and what the runtime refreshes for each request."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-1da4af70252b377a8a0f228d
    resource: repo://scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py
  - id: openwiki-source-82e619426aa8f6afca9cc409
    resource: repo://scaffolds/sdk/crux_scaffold/context_strategies.py
  - id: openwiki-source-2e4596931796dcd1eb3e0bff
    resource: repo://scaffolds/sdk/crux_scaffold/drop_in.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
  - id: openwiki-source-5f6230d62e0bd8106b4b9cf7
    resource: repo://scaffolds/sdk/crux_scaffold/tools.py
  - id: openwiki-source-483328f20fac3331b52cb5f1
    resource: repo://scaffolds/sdk/tests/test_context_strategies.py
  - id: openwiki-source-1131841b0878efeabeb4c7ec
    resource: repo://scaffolds/sdk/tests/test_dynamic_context.py
  - id: openwiki-source-c335a5b5d8a8ce5bb562151d
    resource: repo://scaffolds/sdk/tests/test_restart_context.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

A [drop-in](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/drop_in.py) supplies two kinds of file context. The scaffold reads the persona and declared `context` files during assembly. Use these for stable instructions, such as the smoke test’s `workspace/AGENTS.md`. For a changing progress note, declare `workspace_context` relative to the workspace root. The runtime rereads these bounded excerpts for applicable model calls, so an agent can see newly written progress without rebuilding the scaffold.

Choose a [history strategy](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/context_strategies.py) in the `[context]` table:

| Strategy | What reaches the next call |
| --- | --- |
| `persistent` (default) | Retained conversation history from the SDK session. |
| `trim_recent` | A recent suffix limited by `max_items`, aligned to a user-message boundary so a tool result keeps its call. |
| `compaction` | When the estimated request reaches a token threshold, the orchestrator summarizes an older prefix and keeps recent complete exchanges. A checkpoint lets later calls reuse the summary. |

An orchestrator assigned the `restart_context` tool can start a new context with a deliberate handoff. Current steering and delegate mail have their own delivery state.

The [runtime](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py) adds current resource status, dynamic context and the task after selecting history. Shrinking history alone cannot fix a request whose standing instructions, tools and current inputs already exceed the window. Reduce those inputs or correct the configured window before restarting. See the [strategy tests](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/tests/test_context_strategies.py).
