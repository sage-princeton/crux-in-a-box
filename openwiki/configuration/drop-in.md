---
type: configuration guide
title: Prepare an SDK drop-in
description: How to package a real SDK scaffold.toml, prompts, personas, context, placeholders, extensions, and provider credentials so CRUX can assemble the scaffold before inference.
tags: [sdk, drop-in, configuration, scaffold]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:14:59.752Z
sources:
  - id: openwiki-source-f422e000d6a2f6114e8cec89
    resource: repo://devops/ec2-workspaces/agent-config.sh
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
generated: { by: "openwiki/0.9.0", at: "2026-11-30T22:14:59.752Z" }
---

# Prepare an SDK drop-in before launch

**Reader question:** How do I prepare a real SDK drop-in so the scaffold can assemble it before inference?

**Direct answer:** commit a drop-in with `scaffold.toml`, prompt files, personas, declared context, optional extensions, and `workspace/`; resolve scanned placeholders; then run `python -m crux_scaffold check --drop-in ... --state-dir ...` before starting the Run service.

Use the smoke test as the complete working configuration: [`scaffold.toml`](../../scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml). Core shape:

```toml
orchestrator = "researcher"

[loop]
type = "phased"

[[loop.phases]]
name = "smoke"
prompt = "PROMPT.md"
continue_prompt = "PROMPT.md"
gates = ["note_written"]

[agents.researcher]
persona = "personas/researcher.md"
context = ["workspace/AGENTS.md"]
tools = ["write_file"]
delegates = ["reviewer"]
```

`DropInDirectory.load` parses [`scaffold.toml`](../../scaffolds/sdk/crux_scaffold/config.py), checks placeholders, verifies `workspace/`, and imports extension modules. Prompts are sent verbatim from files such as [`PROMPT.md`](../../scaffolds/sdk/run-harness/google-argon-smoke-test/PROMPT.md); each agent receives its persona plus standing context, while `workspace_context` is re-read from inside the workspace on applicable calls. Path checks prevent declared context from escaping the drop-in or workspace.

Placeholder handling is pre-inference: `{{UPPER_SNAKE}}` and `{{NAME|hint}}` in scanned Markdown/TOML stop `check` or `run` with file and line locations. `OPERATOR_GUIDE.md`, `README.md`, and ordinary unlisted workspace notes are not enforcement targets, so use the guide to tell the operator what to replace.

For EC2 SDK Runs, set `AGENT_PLATFORM=openai-agents`: provisioning stages the committed drop-in at `/srv/crux-run/run-harness`, scaffold code at `/opt/crux-sdk-scaffold`, and state at `/srv/crux-run/state`. Unlike ACP runs, SDK provider credentials come from `[runtime.model_provider]`; `api_key_env` selects which secret is copied into the Run process, and OpenRouter requires a committed OpenRouter-compatible provider.

`check` assembles the same `Scaffold` as `run` and prints runtime, orchestrator, phases, gates, coding agents, resources, and steering without model calls. It fails first on invalid schema references, unresolved placeholders, missing context/workspace/extensions, unsafe context paths, undefined components, missing provider environment variables, and invalid gate/tool wiring. See [`check` tests](../../scaffolds/sdk/tests/test_cli.py) and [`test_drop_in.py`](../../scaffolds/sdk/tests/test_drop_in.py); add custom components via [Extend the SDK scaffold](extend.md).
