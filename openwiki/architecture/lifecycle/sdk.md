---
type: architecture
title: "SDK Run lifecycle"
description: "Follow a drop-in from assembly to a saved phase decision."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
  - id: openwiki-source-d891b1dfb23231ead32963ee
    resource: repo://scaffolds/sdk/tests/test_loop.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

An SDK Run starts from the [drop-in configuration](../../configuration/drop-in.md). Provisioning installs the scaffold and systemd unit on the Box. Starting the unit runs `python -m crux_scaffold run` with the installed harness and state directory. The [composition root](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/scaffold.py) resolves the runtime, tools, loop, gates and resource providers before the first turn.

1. The [loop](../sdk/loop-phases-gates.md) selects a phase prompt. [Context management](../sdk/context-management.md) combines the agent’s instructions, retained conversation and fresh workspace context for the [inference provider](../sdk/inference-provider.md).
2. The orchestrator can call its assigned [tools](../sdk/agent-tools.md), [delegate work](../sdk/multi-agent-orchestration.md) and receive [operator steering](../sdk/steering.md). [Cost tracking](../sdk/cost-tracking.md) supplies the measurements used at budget checks.
3. After the turn, gates decide whether to retry or advance. Saved phase state and workspace files survive a service restart. An interrupted iteration may execute again.

For a Run that has stopped, consult the [host restart policy](../sdk/host-environment.md) and [monitoring and telemetry](../sdk/monitoring-telemetry.md) before restarting it.
