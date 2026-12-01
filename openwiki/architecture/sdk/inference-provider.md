---
type: architecture
title: "Inference provider"
description: "Identify the endpoint, credential and model used for a request."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-f422e000d6a2f6114e8cec89
    resource: repo://devops/ec2-workspaces/agent-config.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
  - id: openwiki-source-ad9a7c2c18785a104eb497c7
    resource: repo://devops/ec2-workspaces/sdk_config.py
  - id: openwiki-source-e03c9cd329868689a36fdf4c
    resource: repo://devops/ec2-workspaces/test_sdk_config.py
  - id: openwiki-source-1da4af70252b377a8a0f228d
    resource: repo://scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py
  - id: openwiki-source-1a6697f16c007dfd0b699349
    resource: repo://scaffolds/sdk/crux_scaffold/cli.py
  - id: openwiki-source-930704eb64a08fad0bf14893
    resource: repo://scaffolds/sdk/crux_scaffold/workspace.py
  - id: openwiki-source-5a1d8fddb5dfa08c48c2fb4e
    resource: repo://scaffolds/sdk/tests/test_openrouter.py
  - id: openwiki-source-f5579d1ce93b4facf7262a7f
    resource: repo://scaffolds/sdk/tests/test_runtime.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

The SDK runtime and the inference endpoint are separate choices. The `openai-agents` runtime can call OpenAI directly or a compatible endpoint such as OpenRouter. Inspect `[runtime.model_provider]` in the [smoke-test configuration](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml) to see which service will receive a request.

For an `openai-compatible` provider, `base_url` selects the endpoint, `api` selects `responses` or `chat-completions`, and `api_key_env` names the environment variable containing the credential. `CRUX_MODEL` selects the Run model. The [runtime](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/agent_runtimes/openai_agents_sdk.py) constructs its client from those settings. Provider-specific `extra_body` can constrain routing. The smoke harness restricts the upstream provider for its intended model. A different model must have compatible routing.

On EC2, the [SDK configuration reader](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-workspaces/sdk_config.py) reads the committed drop-in before provisioning selects which credential to install. Keep the key in the Run secrets. The local `check` verifies assembly without sending a request. The provisioning probe makes a real request, which can expose a model, credential or routing mismatch before a Run begins.
