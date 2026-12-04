---
type: architecture
title: "Scaffold loop, phases, and gates"
description: "Follow a phase through its gates, retries and terminal outcomes."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-9d7fc712b3ef851e4f4c6e54
    resource: repo://scaffolds/sdk/crux_scaffold/gates.py
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-2f1ac5ec6f3d302c57fc15e1
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

A phase defines work and how to decide that it is finished. In the [smoke drop-in](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml), `smoke` reads `PROMPT.md` and selects the command gate `note_written`. The gate runs `test -s SMOKE.md` in the workspace. A nonempty file satisfies this particular check.

## How a phase advances

The [phased loop](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/loop.py) checks the budget before starting an iteration. It runs the orchestrator, then evaluates the phase’s gates after a completed turn. If they all pass, it advances the phase index and clears the pending prompt. An incomplete turn counts as a failed iteration.

```mermaid
flowchart TD
    A["Run the phase turn"] --> B{"Turn completed?"}
    B -->|Yes| C["Evaluate its gates"]
    C --> D{"All gates passed?"}
    D -->|Yes| E["Advance to the next phase"]
    D -->|No| F["Record failure"]
    B -->|No| F
    F --> G{"Iteration limit reached?"}
    G -->|Yes| H["Stop early"]
    G -->|No| I["Save the next prompt and retry"]
```

On failure, a gate can supply the next prompt. Otherwise the loop builds it from the phase’s `continue_prompt` and failed-gate feedback. It saves the decision to `state.json`, optionally waits the phase interval, and retries. Reaching `max_iterations` or a budget limit ends the Run early. An interruption during an unfinished iteration leaves that iteration to rerun on restart.

To change the completion criterion, follow [Add a gate or extension](../../configuration/extend.md). For exit codes and service behavior, see [Host environment](host-environment.md).
