---
type: architecture
title: "Agent tools"
description: "Determine which actions a particular agent can take."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-2314c1fc9cf40f43f22c7789
    resource: repo://scaffolds/sdk/crux_scaffold/openai_agents_sdk/agent_inventory.py
  - id: openwiki-source-24a67b916b416946f4ef61b9
    resource: repo://scaffolds/sdk/crux_scaffold/openai_agents_sdk/sdk_tool_adapter.py
  - id: openwiki-source-2f1ac5ec6f3d302c57fc15e1
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

Start with an agent’s `tools` list in `scaffold.toml`. In the [smoke drop-in](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml), the researcher is assigned `write_file` and the reviewer `read_file`. Calling the reviewer is a separate capability granted by the researcher’s `delegates` list. You can check these assignments with the [local assembly command](../../overview/getting-started.md).

## How an assignment becomes a callable tool

[Scaffold assembly](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/scaffold.py) resolves named tools through the registry, including tools required by gates. The [SDK tool adapter](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/openai_agents_sdk/sdk_tool_adapter.py) wraps each assigned implementation as an SDK function tool, advertises its argument schema, validates the call and supplies the active Run context. File tools operate against the Run’s workspace. Giving a gate a tool for its evaluation does not grant that tool to every agent.

Use an existing [tool implementation](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/tools/registry.py) by name, or configure an instance in the drop-in’s `[tools.<name>]` table. Tools provided by a Model Context Protocol (MCP) server have separate per-agent assignments. Delegate and interactive communication tools are assembled from the configured relationships. Follow [multi-agent orchestration](multi-agent-orchestration.md) for their lifetimes and results.
