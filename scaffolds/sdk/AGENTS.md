# AGENTS.md: contributing to `scaffolds/sdk`

These rules apply to every change under `scaffolds/sdk/`. The secret-hygiene rules in the repo's root `CLAUDE.md` still apply; this file adds what is specific to the scaffold. For the current interfaces, read the [SDK lifecycle](../../openwiki/architecture/lifecycle/sdk.md) and [extension guide](../../openwiki/configuration/extend.md).

## Extend the existing abstractions first

The scaffold runs agents on the OpenAI Agents SDK. Its pluggable parts use interfaces and registries, and a CRUX selects implementations in its `scaffold.toml`. The parts are:

- tools;
- MCP servers for steering and external systems;
- loops and their gates;
- context strategies;
- coding agents;
- telemetry;
- the budget.

A new capability almost always fits one of these. Try the options in this order, and stop at the first that works:

1. **Declare it** in `scaffold.toml` with an existing type: a `command` tool or gate, an MCP server, another phase.
2. **Implement an existing interface in the drop-in's extension module** when the behavior is specific to one CRUX.
3. **Add a built-in implementation of an existing interface** when other CRUXes would use it.
4. **Widen an existing interface** only when an implementation cannot work without it. In the same change, update every implementation and test double.
5. **Add a new abstraction** only when none of the above fits. Say in the PR description why no existing interface fits. Follow the component pattern (`Component`, `Options`, `Registry`), wire it in `scaffold.py` and update the extension guide.

Don't add special cases for one drop-in to the package. Don't add an extension point that has only a hypothetical second user.

Agent orchestration is implemented directly in `openai_agents_sdk/openai_agents_runtime.py`, with each supporting class in its own module under `openai_agents_sdk/`; `[runtime]` configures this integration without a runtime registry. Telemetry and the budget also have no registry.

## Keep the boundaries

- **`scaffold.py` is the only composition root.** Components receive their dependencies and never build one another.
- **Agent SDKs stay in their modules.**
  - `config.py`, `drop_in.py`, `loop.py`, `gates.py`, `tools/`, `usage.py` and `workspace.py` never import an agent SDK.
  - The OpenAI Agents SDK stays in `openai_agents_sdk/` and `context_strategies.py`.
  - Codex stays in `coding_agents.py`.
- **Configuration is declarative and strict.**
  - Configuration models forbid unknown keys.
  - A drop-in that cannot run fails with `InvalidDropInError` before any model call.
  - Read configuration from `RunContext.env`, never from `os.environ`.
- **Every model call is accounted for.** Add its tokens to `ctx.usage` so the budget holds, and make sure it reaches telemetry.
- **Secrets never enter the repo or the logs.** An MCP server gets only the environment it declares.

## Keep the documentation current

When a change affects an extension contract, a drop-in key or Run behavior, follow the OpenWiki guidance in the root `AGENTS.md`. Check the affected page and example against the implementation and its behavior tests.

## Test and check

- For live provider smoke tests, load shared Langfuse settings from AWS SSM `/crux/system/env` in `us-east-1` and verify that the keys resolve to the `CRUX` project before any model call. Keep fetched credentials in process memory. The local `run-system-secrets.json` is not the source for these tests.
- Write the test first. Tests never call a model or the network. Use the doubles in `tests/`, such as scripted models, the scripted coding agent, the fake runtime and the fake Slack MCP server, before writing new ones.
- Run the repository Quality and Tests workflows' checks before pushing. The
  [root development instructions](../../README.md#development) cover test dependencies
  and the pytest command. Run it from the repository root to include the demo site.
- If you change the demo drop-in (`run-harness/web-cms-product-change/`), keep `tests/test_demo.py` passing.
