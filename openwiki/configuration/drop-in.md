---
type: operation
title: "Configure a Run"
description: "Build a drop-in with a task, agent instructions, workspace inputs and a completion criterion."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-f422e000d6a2f6114e8cec89
    resource: repo://devops/ec2-workspaces/agent-config.sh
  - id: openwiki-source-752ec192b90fbecd5bf0c4d2
    resource: repo://devops/ec2-workspaces/provision-workspace-aws-resources.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
  - id: openwiki-source-1a6697f16c007dfd0b699349
    resource: repo://scaffolds/sdk/crux_scaffold/cli.py
  - id: openwiki-source-a09a57c1ede014d92ef0e72b
    resource: repo://scaffolds/sdk/crux_scaffold/config.py
  - id: openwiki-source-2e4596931796dcd1eb3e0bff
    resource: repo://scaffolds/sdk/crux_scaffold/drop_in.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
  - id: openwiki-source-cb77456289cc610c48efd8c5
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/personas/researcher.md
  - id: openwiki-source-f9bf7d24c3547a17c41f9810
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/PROMPT.md
  - id: openwiki-source-2f1ac5ec6f3d302c57fc15e1
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml
  - id: openwiki-source-8dbb635672694479bf6dd02f
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/workspace/AGENTS.md
  - id: openwiki-source-83c2187a3a31bece4feba4d2
    resource: repo://scaffolds/sdk/tests/test_cli.py
  - id: openwiki-source-d984190c0642c5c2e7ab0b12
    resource: repo://scaffolds/sdk/tests/test_drop_in.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

Start from the [smoke drop-in](https://github.com/sage-princeton/crux-in-a-box/tree/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/run-harness/google-argon-smoke-test). Copy the directory before editing it. Its `scaffold.toml` selects a phased loop and names each agent, persona, tool and gate. `PROMPT.md` tells the researcher what to do. `workspace/AGENTS.md` is standing context because the researcher’s `context` list explicitly names it.

1. Edit the phase prompt, workspace inputs and the gate that will recognize a successful result. Assign tools to the agents that need them.
2. Resolve operator placeholders in the declared inputs. The [loader](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/drop_in.py) reports unresolved tokens with their file and line. Set the provider credential in the environment.
3. From `scaffolds/sdk`, run `python -m crux_scaffold check --drop-in /path/to/drop-in --state-dir /tmp/crux-check`. Confirm the printed orchestrator, tools and phase gates. [Getting Started](../overview/getting-started.md) gives a complete example.

The local CLI accepts a private directory. For EC2, `DROP_IN_PATH` must name a repository-relative template present in committed `HEAD`. Use `WORKSPACE_DIR` for private files to overlay on its workspace. Keep credentials in the per-Run secrets. Continue to [deployment](../operations/deploy.md).
