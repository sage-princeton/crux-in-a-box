---
type: quickstart
title: Choose a scaffold and try the SDK
description: Assemble the smoke-test drop-in locally, then choose the guide for your next task.
tags: [quickstart, sdk, acp, local-check]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:36:45.953Z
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
generated: { by: "codex", at: "2026-11-30T22:36:15.080Z" }
---

## Start here

Choose the SDK when a task defines its own prompts, tools and completion checks. Choose ACP to send work to Codex or Claude through a shared AgentRQ controller. You can try the SDK on your computer before provisioning a Box.

From the repository root, create a Python 3.12 environment and install the [SDK requirements](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/scaffolds/sdk/requirements.txt).

```bash
cd scaffolds/sdk
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
CRUX_MODEL=check OPENROUTER_API_KEY=unused python -m crux_scaffold check --drop-in run-harness/google-argon-smoke-test --state-dir /tmp/crux-smoke-state
```

A successful check exits zero and prints `phase smoke: gates [note_written] max_iterations 1`. The placeholder model and key are sufficient because this command assembles the drop-in without sending model requests.

## Operate a Run

For provisioned infrastructure, go to [Deploy a Run box from the Invoker](operations/deploy.md), then [Observe and recover a stalled Run](operations/observe-and-recover.md), and [Tear down one Run without losing shared state](operations/teardown.md).

## Configure and extend

Change a drop-in or add the smoke gate in [Prepare an SDK drop-in](configuration/drop-in.md) and [Add a gate or extension to the SDK scaffold](configuration/extend.md).

## How CRUX works

For ownership of control, execution, durable state, and observations across SDK and ACP, read [Run lifecycle: control, execution, state, and observations](architecture/run-lifecycle.md).
