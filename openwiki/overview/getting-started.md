---
type: overview
title: "Getting Started"
description: "Assemble the sample SDK drop-in locally and recognize a successful check."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-1da4af70252b377a8a0f228d
    resource: repo://scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py
  - id: openwiki-source-1a6697f16c007dfd0b699349
    resource: repo://scaffolds/sdk/crux_scaffold/cli.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
  - id: openwiki-source-930704eb64a08fad0bf14893
    resource: repo://scaffolds/sdk/crux_scaffold/workspace.py
  - id: openwiki-source-f9bf7d24c3547a17c41f9810
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/PROMPT.md
  - id: openwiki-source-2f1ac5ec6f3d302c57fc15e1
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml
  - id: openwiki-source-83c2187a3a31bece4feba4d2
    resource: repo://scaffolds/sdk/tests/test_cli.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

Try the [sample SDK drop-in](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml) before deploying a Box. Its task asks a researcher to write a file and a reviewer to read it. This first check only assembles the agents, tools and gate.

From the repository root, with Python 3.12 installed, run:

```sh
cd scaffolds/sdk
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
CRUX_MODEL=check OPENROUTER_API_KEY=unused python -m crux_scaffold check \
  --drop-in run-harness/google-argon-smoke-test --state-dir /tmp/crux-smoke-state
```

Look for `phase smoke: gates [note_written] max_iterations 1`. Exit zero means the [CLI](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/cli.py) loaded the drop-in successfully. The dummy model and credential work because `check` makes no inference request. A live `run` needs the configured provider and credentials.

Next, [configure your own Run](../configuration/drop-in.md). To send tasks to Codex or Claude through AgentRQ instead, read the [ACP lifecycle](../architecture/lifecycle/acp.md).
