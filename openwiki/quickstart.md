---
type: quickstart
title: "Quickstart: choose SDK or ACP and get a first local success"
description: "Choose the CRUX route to start with and run the SDK scaffold's local check path without cloud provisioning. Includes prerequisites, exact working directory, command, and the observable assembly result."
tags: [quickstart, sdk, acp, local-check]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:14:59.752Z
sources:
  - id: openwiki-source-1da4af70252b377a8a0f228d
    resource: repo://scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py
  - id: openwiki-source-1a6697f16c007dfd0b699349
    resource: repo://scaffolds/sdk/crux_scaffold/cli.py
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
  - id: openwiki-source-930704eb64a08fad0bf14893
    resource: repo://scaffolds/sdk/crux_scaffold/workspace.py
  - id: openwiki-source-b843f1857f75c8b64b0b81c0
    resource: repo://scaffolds/sdk/requirements.txt
  - id: openwiki-source-2f1ac5ec6f3d302c57fc15e1
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml
  - id: openwiki-source-83c2187a3a31bece4feba4d2
    resource: repo://scaffolds/sdk/tests/test_cli.py
generated: { by: "openwiki/0.9.0", at: "2026-11-30T22:14:59.752Z" }
---

# Quickstart: choose SDK or ACP and get a first local success

**Reader question:** How do I choose SDK or ACP and get one observable CRUX result in two minutes without cloud provisioning?

**Direct answer:** choose the SDK path for the first local success. The SDK `check` command validates a drop-in and prints its assembly without model calls; use ACP later when your next task is a deployed Run with a controller/gateway.

Prerequisites: Python with the SDK requirements installed, and a shell in `scaffolds/sdk`:

```bash
pip install -r requirements.txt
CRUX_MODEL=check OPENROUTER_API_KEY=unused python -m crux_scaffold check --drop-in run-harness/google-argon-smoke-test --state-dir /tmp/crux-smoke-state
```

The command should exit `0` and print the scaffold assembly. The visible result includes the smoke-test drop-in assembled as `runtime openai-agents; orchestrator researcher`, `model provider openai-compatible (responses)`, the `researcher` agent with `write_file` and `reviewer`, the `reviewer` agent with `read_file`, `phase smoke: gates [note_written] max_iterations 1`, and `gate note_written: command`. `CRUX_MODEL` is still required because model selection is part of assembly; `OPENROUTER_API_KEY=unused` satisfies the configured provider credential check for this no-inference validation.

## Start here

Use the local SDK check above first. Then prepare a real SDK drop-in in [Prepare an SDK drop-in](configuration/drop-in.md).

## Operate a Run

When you are ready to use provisioned infrastructure, go to [Deploy a Run box from the Invoker](operations/deploy.md), then [Observe and recover a stalled Run](operations/observe-and-recover.md), and [Tear down one Run without losing shared state](operations/teardown.md).

## Configure and extend

Change the drop-in or add the smoke gate in [Prepare an SDK drop-in](configuration/drop-in.md) and [Add a gate or extension to the SDK scaffold](configuration/extend.md).

## How CRUX works

For ownership of control, execution, durable state, and observations across SDK and ACP, read [Run lifecycle: control, execution, state, and observations](architecture/run-lifecycle.md).
