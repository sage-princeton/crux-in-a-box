---
type: architecture
title: "Monitoring and telemetry"
description: "Read SDK observations in Langfuse and process outcomes in the journal."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-1da4af70252b377a8a0f228d
    resource: repo://scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py
  - id: openwiki-source-1a6697f16c007dfd0b699349
    resource: repo://scaffolds/sdk/crux_scaffold/cli.py
  - id: openwiki-source-9d7fc712b3ef851e4f4c6e54
    resource: repo://scaffolds/sdk/crux_scaffold/gates.py
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-3015d4a3b4891575d7ada210
    resource: repo://scaffolds/sdk/crux_scaffold/telemetry.py
  - id: openwiki-source-58b2a5b0824ffe0daf341b7c
    resource: repo://scaffolds/sdk/tests/test_telemetry.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

Use Langfuse to inspect turns and tool calls. Use the systemd journal to find out why the process stopped. For the Run named `trial-1`, the SDK uses the Run slug as its Langfuse session ID and its lowercased slug as the environment. [Run identity](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/telemetry.py) also supplies the platform, configured model and effort, plus a workspace identifier when present.

The loop opens a trace around each phase iteration. Agent and model observations nest under the workflow. Generations can carry input, output and usage. For the smoke Run, follow the researcher’s `write_file` call, delegation to `reviewer` and its `read_file` result. A [gate observation](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/gates.py) is an evaluator named `gate:<name>` with phase and iteration in its input and the pass/fail result in its output. Steering and context selection emit named spans.

On the Box, run `sudo journalctl -u crux-sdk-run -n 200 --no-pager`. The [CLI](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/cli.py) writes the loop outcome, phase and final output on completion, or a configuration, request, context-limit or stop diagnostic on the relevant exit path. Both output streams go to journald. For a missing trace, also inspect exporter errors and local state before drawing conclusions about progress. See [host restart behavior](host-environment.md).
