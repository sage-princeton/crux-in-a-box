---
type: architecture
title: "Multi-agent orchestration"
description: "Trace a synchronous delegate call or coordinate a background delegate."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-2314c1fc9cf40f43f22c7789
    resource: repo://scaffolds/sdk/crux_scaffold/openai_agents_sdk/agent_inventory.py
  - id: openwiki-source-c7167d2ce5f82585e5398239
    resource: repo://scaffolds/sdk/crux_scaffold/openai_agents_sdk/openai_agents_runtime.py
  - id: openwiki-source-a3f0dc259408101043f924c4
    resource: repo://scaffolds/sdk/tests/test_interactive_delegates.py
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

The drop-in names one orchestrator and lists the delegates each agent can call. In the [smoke harness](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml), the researcher writes `SMOKE.md` and asks the reviewer to read it. The reviewer gets the brief, its own persona and its assigned `read_file` tool. The researcher receives the result as a tool response.

## Choose how the delegate returns its result

By default, the [runtime](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/openai_agents_sdk/openai_agents_runtime.py) exposes an SDK delegate as a named tool and waits for its answer. A declared coding-agent delegate uses its own runner and execution policy.

Set `runtime.interactive_delegates = true` for direct background delegates of the orchestrator. Starting one returns a task ID. The orchestrator can send instructions with `send_message`, request progress, interrupt a task, or collect completed results through `delegate_inbox`. Delegates use `ask_pi` and `report_progress` to send messages back. The next model call includes pending messages for its recipient. A request for progress returns a receipt. The report arrives separately.

[Task management](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/delegate_tasks.py) tracks the running work, and [SQLite mailboxes](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/delegate_mailboxes.py) retain messages and task state. Use [operator steering](steering.md) for human input to the orchestrator.

See [sending and collecting delegate mail](multi-agent-orchestration/mailboxes.md) when a worker needs a decision while it is still running.
