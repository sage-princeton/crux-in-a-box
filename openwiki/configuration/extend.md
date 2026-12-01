---
type: contributing
title: "Add a gate or extension"
description: "Configure the smoke-test command gate or register a new gate type."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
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
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

Use a command gate when the completion criterion is observable in the workspace. The [smoke drop-in](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml) requires a nonempty `SMOKE.md`:

```toml
[gates.note_written]
type = "command"
command = "test -s SMOKE.md"

[[loop.phases]]
name = "smoke"
prompt = "PROMPT.md"
continue_prompt = "PROMPT.md"
gates = ["note_written"]
```

The loop resolves `note_written` during assembly. After a completed turn, the command runs in the workspace. Exit zero passes. On failure the command gate returns feedback that the [phased loop](../architecture/sdk/loop-phases-gates.md) can feed into the next iteration. Run the [local check](../overview/getting-started.md) to verify that the phase actually selects this gate.

For a check the built-ins cannot express, list a Python module under the drop-in’s top-level `extensions`. The [loader](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/drop_in.py) imports it before the scaffold resolves component types. Register a [`Gate` subclass](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/gates.py) with `@GATES.register`, give it a unique `type_name` and implement `async evaluate(ctx)` returning a `GateResult`. Let the base `check` method record the evaluator observation. The [gate tests](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/tests/test_gates.py) show the success and failure contracts.
