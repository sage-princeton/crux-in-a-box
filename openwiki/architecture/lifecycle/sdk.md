---
type: architecture
title: "SDK Run lifecycle"
description: "Follow a drop-in from assembly to a saved phase decision."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

An SDK Run starts from the [drop-in configuration](../../configuration/drop-in.md). Provisioning installs the scaffold and systemd unit on the Box. Starting the unit runs `python -m crux_scaffold run` with the installed harness and state directory. The [scaffold setup](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/scaffold.py) builds the OpenAI Agents SDK runtime, gives each agent its tools and connects the loop, gates and resource providers before the first turn. A gate is a check that decides whether a phase has finished.

## What happens during a phase

1. The [loop](../sdk/loop-phases-gates.md) selects a phase prompt. [Context management](../sdk/context-management.md) combines the agent’s instructions, retained conversation and fresh workspace context for the [inference provider](../sdk/inference-provider.md).
2. The orchestrator can call its assigned [tools](../sdk/agent-tools.md), [delegate work](../sdk/multi-agent-orchestration.md) and receive [operator steering](../sdk/steering.md). [Cost tracking](../sdk/cost-tracking.md) supplies the measurements used at budget checks.
3. After the turn, gates decide whether to retry or advance. Saved phase state and workspace files survive a service restart. An interrupted iteration may execute again.

For a Run that has stopped, consult the [host restart policy](../sdk/host-environment.md) and [monitoring and telemetry](../sdk/monitoring-telemetry.md) before restarting it.
