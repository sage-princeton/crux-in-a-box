---
type: configuration guide
title: Prepare an SDK drop-in
description: How to package and validate an SDK scaffold.toml, prompts, personas, context, placeholders, provider credentials, and EC2 staging inputs before inference.
tags: [sdk, drop-in, configuration, scaffold]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:36:15.080Z
sources:
  - id: openwiki-source-f422e000d6a2f6114e8cec89
    resource: repo://devops/ec2-workspaces/agent-config.sh
  - id: openwiki-source-752ec192b90fbecd5bf0c4d2
    resource: repo://devops/ec2-workspaces/provision-workspace-aws-resources.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
  - id: openwiki-source-ad9a7c2c18785a104eb497c7
    resource: repo://devops/ec2-workspaces/sdk_config.py
  - id: openwiki-source-1da4af70252b377a8a0f228d
    resource: repo://scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py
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
generated: { by: "codex", at: "2026-11-30T22:36:15.080Z" }
---

# Prepare an SDK drop-in

Build a drop-in folder with `scaffold.toml`, prompt files, personas, declared context, optional extensions, and a `workspace/`, then run `python -m crux_scaffold check --drop-in <folder> --state-dir <state>`. The local CLI accepts a private folder.

Use the smoke test as the complete shape: [`scaffold.toml`](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml) declares the `researcher` orchestrator, an `openai-agents` runtime, a phased `smoke` loop, `PROMPT.md`, a `note_written` command gate, `personas/researcher.md`, `workspace/AGENTS.md`, the `write_file` tool, and a reviewer delegate. `DropInDirectory.load` parses the TOML, scans placeholders, checks the configured workspace, and imports extension modules before `Scaffold` wires runtime, loop, gates, tools, resources, coding agents, and instructions.

Prompts are read from files and stripped only at the edges. Agent instructions combine the persona with standing context; `workspace_context` is re-read from inside the workspace on applicable calls, bounded, timestamped, and tolerant of not-yet-created files. Paths are resolved against their declared root, so absolute paths, `..`, and symlink escapes fail.

Placeholder scanning rejects unresolved `{{UPPER_SNAKE}}` or `{{NAME|hint}}` in scanned Markdown/TOML before inference, with file and line locations. Ordinary workspace notes are skipped unless declared as inputs.

`check` assembles the same `Scaffold` as `run`, prints the assembly, and makes no model call. Use the reported file, line or component name to fix an assembly error and repeat the check.

For EC2 SDK runs, set `AGENT_PLATFORM=openai-agents`, but treat staging differently from the local CLI: `DROP_IN_PATH` must be a repo-relative, committed template staged from `HEAD` to `/srv/crux-run/run-harness`; optional `WORKSPACE_DIR` can overlay private local workspace inputs afterward. Do not commit secrets or private workspace data. Provider credentials come from `[runtime.model_provider].api_key_env`; OpenRouter provisioning requires a committed OpenRouter-compatible provider. Add custom components through [Extend the SDK scaffold](extend.md).
