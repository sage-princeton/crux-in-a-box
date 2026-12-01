---
type: architecture
title: "Steering"
description: "Deliver operator instructions and track requests for help."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-1da4af70252b377a8a0f228d
    resource: repo://scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
  - id: openwiki-source-e010eb5a1262eb593b194f88
    resource: repo://scaffolds/sdk/crux_scaffold/steering.py
  - id: openwiki-source-5f6230d62e0bd8106b4b9cf7
    resource: repo://scaffolds/sdk/crux_scaffold/tools.py
  - id: openwiki-source-930704eb64a08fad0bf14893
    resource: repo://scaffolds/sdk/crux_scaffold/workspace.py
  - id: openwiki-source-78c0a894604cfcbba3d192cf
    resource: repo://scaffolds/sdk/tests/test_steering_runtime.py
  - id: openwiki-source-a6f774249e602aac5c58dbf8
    resource: repo://scaffolds/sdk/tests/test_steering.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

Use Slack to steer the orchestrator during an SDK Run. The optional `[runtime.steering]` configuration selects a declared Slack MCP server, a channel ID and an `after_ts` cursor. Set `thread_ts` to restrict delivery to one thread. [Scaffold assembly](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/scaffold.py) validates the server and assigns the orchestrator as recipient.

The [steering transport](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/steering.py) polls channel history or thread replies at runtime boundaries, subject to its polling interval. It records the source, cursor and pending messages in `steering.json` under the state directory. The runtime includes new messages on the orchestrator’s next applicable model call. A Slack post does not interrupt a model call already in flight. To route a decision on to a worker, use [delegate communication](multi-agent-orchestration.md).

```mermaid
flowchart TD
    cfg["runtime.steering configured"] --> srv["MCP server starts with Slack filtering for agents"]
    cfg --> raw["Steering uses unfiltered MCP calls"]
    boundary["Before orchestrator model call or cooperative wait"] --> poll["Steering.poll scans Slack pages"]
    poll --> ok{"scan succeeds"}
    ok -- yes --> inbox["in-scope human non-bot posts become pending"]
    ok -- no --> status["durable status records read failure"]
    inbox --> envelope["runtime writes operator_steering envelope to session"]
    envelope --> delivered["message marked delivered"]
    delivered --> model["model input includes envelope and status tail"]
```

For outbound requests, assign the orchestrator the `escalate` tool. It posts the failure, diagnosis, requested operator action and what work can continue. The outbox tracks each `request_id`. If the sender stops with delivery uncertain, inspect the channel before issuing another request to avoid sending it twice. The [steering tests](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/tests/test_steering.py) cover cursor movement and outbound handling.
