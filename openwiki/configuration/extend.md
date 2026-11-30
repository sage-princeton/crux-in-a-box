---
type: configuration guide
title: Add a gate or extension to the SDK scaffold
description: Shows how to add the smoke-test note_written command gate, how phased loops use gate feedback, and when to load custom Python extensions.
tags: [sdk, gates, configuration, extensions]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:14:59.752Z
sources:
  - id: openwiki-source-0e22a0c472d5a91e3fdcf4d7
    resource: repo://scaffolds/sdk/crux_scaffold/components.py
  - id: openwiki-source-2e4596931796dcd1eb3e0bff
    resource: repo://scaffolds/sdk/crux_scaffold/drop_in.py
  - id: openwiki-source-9d7fc712b3ef851e4f4c6e54
    resource: repo://scaffolds/sdk/crux_scaffold/gates.py
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
  - id: openwiki-source-2f1ac5ec6f3d302c57fc15e1
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml
  - id: openwiki-source-d984190c0642c5c2e7ab0b12
    resource: repo://scaffolds/sdk/tests/test_drop_in.py
  - id: openwiki-source-c4a7574980e2e66c3d5a4c4e
    resource: repo://scaffolds/sdk/tests/test_gates.py
  - id: openwiki-source-d891b1dfb23231ead32963ee
    resource: repo://scaffolds/sdk/tests/test_loop.py
generated: { by: "openwiki/0.9.0", at: "2026-11-30T22:14:59.752Z" }
---

# Add the `note_written` gate

**Reader question:** How do I add the `note_written` command gate, and when do I need a custom implementation?

**Direct answer:** Use the built-in `command` gate first; write an extension only when no registered gate, tool, loop, runtime, or resource component can express the behavior.

In `scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml`, the smoke drop-in declares a gate that passes only when the workspace file `SMOKE.md` exists and is non-empty:

```toml
[gates.note_written]
type = "command"
command = "test -s SMOKE.md"
```

The `smoke` phase selects that exact gate by name:

```toml
[[loop.phases]]
name = "smoke"
prompt = "PROMPT.md"
continue_prompt = "PROMPT.md"
gates = ["note_written"]
```

At assembly, the scaffold builds `config.gates` through the gate registry and passes them into the configured loop. The phased loop rejects a phase that names an undefined gate, so selection errors fail before inference. After each completed orchestrator turn, the loop calls each selected gate with the run context, drop-in, runtime, phase, iteration, and final output.

```mermaid
flowchart TD
    A["Orchestrator turn completes"] --> B["Run selected phase gates"]
    B --> C{"All gates passed"}
    C -->|Yes| D["Advance to next phase"]
    C -->|No| E["Build continue prompt from gate feedback"]
    E --> F["Save state and continue loop"]
```

This shows the built-in phased-loop gate decision after an SDK turn.

A command gate runs its shell command from the workspace root. It passes when the command exits `0`; its feedback includes the command plus the exit code and combined output, truncated to the gate feedback limit. Every gate result is recorded as telemetry named `gate:<name>` with evaluator kind and phase/iteration input. If a gate fails, the loop substitutes failed-gate feedback into the phase `continue_prompt`, saves state, optionally waits the phase interval, and starts another iteration until the phase passes or its iteration limit is reached.

Use `extensions = [...]` only for behavior the built-ins cannot cover. The drop-in loader imports each listed Python module; imported modules register component classes with registries such as `GATES`. Custom gates implement the `Gate` interface and return `GateResult`. See the gate behavior tests for command execution, telemetry, and feedback, and the drop-in tests for extension import and registration.

Related: [Prepare a real SDK drop-in](drop-in.md) and [Run lifecycle](../architecture/run-lifecycle.md).
