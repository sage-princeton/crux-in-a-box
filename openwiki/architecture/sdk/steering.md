---
type: architecture
title: "Steering"
description: "Deliver operator instructions and track requests for help."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-c7167d2ce5f82585e5398239
    resource: repo://scaffolds/sdk/crux_scaffold/openai_agents_sdk/openai_agents_runtime.py
  - id: openwiki-source-e010eb5a1262eb593b194f88
    resource: repo://scaffolds/sdk/crux_scaffold/steering.py
  - id: openwiki-source-eb3e7302d77c9535f7632285
    resource: repo://scaffolds/sdk/crux_scaffold/tools/escalate.py
  - id: openwiki-source-78c0a894604cfcbba3d192cf
    resource: repo://scaffolds/sdk/tests/test_steering_runtime.py
  - id: openwiki-source-a6f774249e602aac5c58dbf8
    resource: repo://scaffolds/sdk/tests/test_steering.py
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

Use Slack to steer the orchestrator during an SDK Run. The optional `[runtime.steering]` configuration selects a declared Slack MCP server, a channel ID and an `after_ts` cursor. Set `thread_ts` to restrict delivery to one thread. [Scaffold assembly](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/scaffold.py) validates the server and assigns the orchestrator as recipient.

## When a Slack message reaches the agent

The [steering transport](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/steering.py) polls channel history or thread replies at runtime boundaries, subject to its polling interval. It records the source, cursor and pending messages in `steering.json` under the state directory. The runtime includes new messages on the orchestrator’s next applicable model call. A Slack post does not interrupt a model call already in flight. To route a decision on to a worker, use [delegate communication](multi-agent-orchestration.md).

## Ask the operator for help

For outbound requests, assign the orchestrator the `escalate` tool. It posts the failure, diagnosis, requested operator action and what work can continue. The outbox tracks each `request_id`. If the sender stops with delivery uncertain, inspect the channel before issuing another request to avoid sending it twice. The [steering tests](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/tests/test_steering.py) cover cursor movement and outbound handling.
