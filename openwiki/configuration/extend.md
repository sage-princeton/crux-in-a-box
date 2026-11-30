---
type: configuration guide
title: Add a gate or extension to the SDK scaffold
description: Shows how to add the smoke-test note_written command gate, how a phase selects it, and when a custom registered extension is warranted.
tags: [sdk, gates, configuration, extensions]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:36:15.080Z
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
generated: { by: "codex", at: "2026-11-30T22:36:15.080Z" }
---

# Add the `note_written` gate

Use the built-in `command` gate before writing custom code. The smoke-test drop-in declares `note_written` in [`scaffold.toml`](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml):

```toml
[gates.note_written]
type = "command"
command = "test -s SMOKE.md"
```

The `smoke` phase selects that gate by name:

```toml
[[loop.phases]]
name = "smoke"
prompt = "PROMPT.md"
continue_prompt = "PROMPT.md"
gates = ["note_written"]
```

During assembly, the scaffold creates configured gates through the [`GATES` registry](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/scaffolds/sdk/crux_scaffold/scaffold.py#L46-L49) and supplies them to the configured loop. The phased loop rejects a phase that names an undefined gate before inference starts. After a completed orchestrator turn, the loop checks the selected phase gates with run context, drop-in, runtime, phase, iteration, and final output.

```mermaid
flowchart TD
    A["Orchestrator turn completes"] --> B["Run selected phase gates"]
    B --> C{"All gates passed"}
    C -->|Yes| D["Advance to next phase"]
    C -->|No| E["Build continue prompt from gate feedback"]
    E --> F["Save state and continue loop"]
```


A command gate runs its shell command from the workspace root. It passes on exit code `0`; failure feedback includes the command, exit code, and recent combined output. Every gate check records telemetry as `gate:<name>` with evaluator kind, phase, iteration, and result. If a gate fails, the loop injects failed-gate feedback into the phase `continue_prompt`, saves state, optionally waits the phase interval, and tries another iteration until the gates pass or limits stop it.

Add `extensions = [...]` only when registered built-in gates, tools, loops, runtimes, or resources cannot express the behavior. The drop-in loader imports each listed Python module, and imported modules register component classes with registries such as `GATES`. Registry-backed component options reject unknown keys, and conflicting type names are rejected. A custom gate should subclass the [`Gate`](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/scaffolds/sdk/crux_scaffold/gates.py#L50-L73) contract, implement async `evaluate`, and return `GateResult`; the base `check` wrapper records telemetry.

See [Prepare an SDK drop-in](drop-in.md) to load the extension and check its wiring.
