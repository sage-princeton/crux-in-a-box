---
type: architecture
title: "Agent tools"
description: "Determine which actions a particular agent can take."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-1da4af70252b377a8a0f228d
    resource: repo://scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py
  - id: openwiki-source-a09a57c1ede014d92ef0e72b
    resource: repo://scaffolds/sdk/crux_scaffold/config.py
  - id: openwiki-source-fec63acf3b2e077a2f8bd729
    resource: repo://scaffolds/sdk/crux_scaffold/scaffold.py
  - id: openwiki-source-5f6230d62e0bd8106b4b9cf7
    resource: repo://scaffolds/sdk/crux_scaffold/tools.py
  - id: openwiki-source-930704eb64a08fad0bf14893
    resource: repo://scaffolds/sdk/crux_scaffold/workspace.py
  - id: openwiki-source-f5579d1ce93b4facf7262a7f
    resource: repo://scaffolds/sdk/tests/test_runtime.py
  - id: openwiki-source-5b3274b1c1d493d0ae214058
    resource: repo://scaffolds/sdk/tests/test_workspace.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

Start with an agent’s `tools` list in `scaffold.toml`. In the [smoke drop-in](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml), the researcher is assigned `write_file` and the reviewer `read_file`. Calling the reviewer is a separate capability granted by the researcher’s `delegates` list. You can check these assignments with the [local assembly command](../../overview/getting-started.md).

[Scaffold assembly](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/scaffold.py) resolves named tools through the registry, including tools required by gates. The [runtime](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py) wraps each assigned implementation as an SDK function tool, advertises its argument schema, validates the call and supplies the active Run context. File tools operate against the Run’s workspace. Giving a gate a tool for its evaluation does not grant that tool to every agent.

Use an existing [tool implementation](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/tools.py) by name, or configure an instance in the drop-in’s `[tools.<name>]` table. MCP servers have separate per-agent assignments. Delegate and interactive communication tools are assembled from the configured relationships. Follow [multi-agent orchestration](multi-agent-orchestration.md) for their lifetimes and results.
