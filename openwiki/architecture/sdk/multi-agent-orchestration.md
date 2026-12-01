---
type: architecture
title: "Multi-agent orchestration"
description: "Trace a synchronous delegate call or coordinate a background delegate."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-1da4af70252b377a8a0f228d
    resource: repo://scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py
  - id: openwiki-source-f6aee9ce3fa51bfd623368ae
    resource: repo://scaffolds/sdk/crux_scaffold/coding_agents.py
  - id: openwiki-source-50a8b57384873df23801b184
    resource: repo://scaffolds/sdk/crux_scaffold/delegate_mailboxes.py
  - id: openwiki-source-8bedd905fffc6d44210140eb
    resource: repo://scaffolds/sdk/crux_scaffold/delegate_tasks.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
  - id: openwiki-source-a3f0dc259408101043f924c4
    resource: repo://scaffolds/sdk/tests/test_interactive_delegates.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

The drop-in names one orchestrator and lists the delegates each agent can call. In the [smoke harness](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml), the researcher writes `SMOKE.md` and asks the reviewer to read it. The reviewer gets the brief, its own persona and its assigned `read_file` tool. The researcher receives the result as a tool response.

By default, the [runtime](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py) exposes an SDK delegate as a named tool and waits for its answer. A declared coding-agent delegate uses its own runner and execution policy.

Set `runtime.interactive_delegates = true` for direct background delegates of the orchestrator. Starting one returns a task ID. The orchestrator can send instructions with `send_message`, request progress, interrupt a task, or collect completed results through `delegate_inbox`. Delegates use `ask_pi` and `report_progress` to send messages back. The next model call includes pending messages for its recipient. A request for progress returns a receipt. The report arrives separately.

[Task management](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/delegate_tasks.py) tracks the running work, and [SQLite mailboxes](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/delegate_mailboxes.py) retain messages and task state. Use [operator steering](steering.md) for human input to the orchestrator.
