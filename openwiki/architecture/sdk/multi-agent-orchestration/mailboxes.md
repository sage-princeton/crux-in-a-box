---
type: architecture
title: "Sending and collecting delegate mail"
description: "Follow a question from a background delegate and see what to do after a restart."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-50a8b57384873df23801b184
    resource: repo://scaffolds/sdk/crux_scaffold/delegate_mailboxes.py
  - id: openwiki-source-0c4e1b20797b9144833e2573
    resource: repo://scaffolds/sdk/tests/test_delegate_mailboxes.py
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

Use a mailbox when a background worker needs a decision before it can finish. With interactive delegates enabled, starting work returns a task ID. Keep it with the brief so that an instruction or reply reaches the intended worker.

## Deliver a question and a reply

1. The worker uses `ask_pi` to ask the lead agent a question. It can also send a progress report without asking for a response.
2. The lead agent reads its inbox and replies with `send_message` to the task. Sending records a message. The recipient receives pending mail at its next delivery opportunity.
3. Collect the final answer through `delegate_inbox`. A delivery record says the message was handed to an input or steering interface. To establish what the worker actually did, inspect its result.

## Recover interrupted work

The [mailbox store](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/delegate_mailboxes.py) persists tasks, messages and delivery state in SQLite. On startup, recovery marks previously running work as interrupted. The lead agent can inspect and explicitly resume or collect that task. A pending message alone does not start a new lead-agent turn.

The [interactive delegate tests](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/tests/test_interactive_delegates.py) exercise the conversation. Return to [Multi-agent orchestration](../multi-agent-orchestration.md) to choose between a background worker and a synchronous delegate.
