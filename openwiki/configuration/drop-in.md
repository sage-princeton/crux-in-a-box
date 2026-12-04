---
type: operation
title: "Configure a Run"
description: "Build a drop-in with a task, agent instructions, workspace inputs and a completion criterion."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-752ec192b90fbecd5bf0c4d2
    resource: repo://devops/ec2-workspaces/provision-workspace-aws-resources.sh
  - id: openwiki-source-2e4596931796dcd1eb3e0bff
    resource: repo://scaffolds/sdk/crux_scaffold/drop_in.py
  - id: openwiki-source-2f1ac5ec6f3d302c57fc15e1
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

Start from the [smoke drop-in](https://github.com/sage-princeton/crux-in-a-box/tree/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/run-harness/google-argon-smoke-test). Copy the directory before editing it. Its `scaffold.toml` selects a phased loop and names each agent, persona, tool and gate. `PROMPT.md` tells the researcher what to do. `workspace/AGENTS.md` is standing context because the researcher’s `context` list explicitly names it.

## Prepare and check the inputs

1. Edit the phase prompt, workspace inputs and the gate that will recognize a successful result. Assign tools to the agents that need them.
2. Resolve operator placeholders in the declared inputs. The [loader](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/drop_in.py) reports unresolved tokens with their file and line. Set the provider credential in the environment.
3. From `scaffolds/sdk`, run `python -m crux_scaffold check --drop-in /path/to/drop-in --state-dir /tmp/crux-check`. Confirm the printed orchestrator, tools and phase gates. [Getting Started](../overview/getting-started.md) gives a complete example.

The local CLI accepts a private directory. For EC2, `DROP_IN_PATH` must name a repository-relative template present in committed `HEAD`. Use `WORKSPACE_DIR` for private files to overlay on its workspace. Keep credentials in the per-Run secrets. Continue to [deployment](../operations/deploy.md).

If the task needs an extra program on the Box, [declare and check its software](drop-in/software-manifest.md) before deploying.
