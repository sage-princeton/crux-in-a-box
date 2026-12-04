---
type: architecture
title: "How compaction preserves history"
description: "Choose when to summarize a conversation and diagnose a request that still will not fit."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-82e619426aa8f6afca9cc409
    resource: repo://scaffolds/sdk/crux_scaffold/context_strategies.py
  - id: openwiki-source-483328f20fac3331b52cb5f1
    resource: repo://scaffolds/sdk/tests/test_context_strategies.py
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

Use compaction when the lead agent needs earlier decisions but replaying every exchange would fill the model’s context window. The scaffold keeps the original conversation in SQLite. For a new model call it can substitute a summary of older messages and keep recent complete exchanges, including tool calls and their results.

## Choose when to summarize

Set `type = "compaction"` in the drop-in’s `[context]` table. Set `context_window_tokens` to the actual model window. The [strategy](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/context_strategies.py) uses up to 90% of that window as its trigger. A lower `trigger_tokens` can bring summarization forward. `keep_recent_items` is a target for recent messages, so an exchange can cross that boundary to stay intact.

## What survives a restart

The strategy saves a checkpoint in the Run state directory with the summary, count of covered items and a digest of that prefix. On a later call it can reuse a checkpoint whose digest matches the stored conversation. If summarization fails, the original history remains available. An orchestrator can also make a deliberate handoff through the separately assigned `restart_context` tool.

If the request still exceeds the limit, check the size of the standing instructions, available tools, current task and workspace excerpts. Summarizing old messages can only reduce the history portion. The [behavior tests](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/tests/test_context_strategies.py) cover history retention and failure. For the other strategies, return to [Context management](../context-management.md).
