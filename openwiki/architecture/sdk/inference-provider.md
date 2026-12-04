---
type: architecture
title: "Inference provider"
description: "Identify the endpoint, credential and model used for a request."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-ad9a7c2c18785a104eb497c7
    resource: repo://devops/ec2-workspaces/sdk_config.py
  - id: openwiki-source-b833fd4f142214280a74b536
    resource: repo://scaffolds/sdk/crux_scaffold/openai_agents_sdk/model_connection.py
  - id: openwiki-source-43b516ff408d70a2ab937d02
    resource: repo://scaffolds/sdk/crux_scaffold/openai_agents_sdk/runtime_config.py
  - id: openwiki-source-2f1ac5ec6f3d302c57fc15e1
    resource: repo://scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

The scaffold uses the OpenAI Agents SDK. Choose where it sends model requests in the drop-in. It can call OpenAI directly or a compatible endpoint such as OpenRouter. Inspect `[runtime.model_provider]` in the [smoke-test configuration](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/run-harness/google-argon-smoke-test/scaffold.toml) to see which service will receive a request.

For an `openai-compatible` provider, `base_url` selects the endpoint, `api` selects `responses` or `chat-completions`, and `api_key_env` names the environment variable containing the credential. `CRUX_MODEL` selects the Run model. The [model connection](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/scaffolds/sdk/crux_scaffold/openai_agents_sdk/model_connection.py) constructs its client from those settings. Provider-specific `extra_body` can constrain routing. The smoke harness restricts the upstream provider for its intended model. A different model must have compatible routing.

## Check the credential before launch

On EC2, the [SDK configuration reader](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/sdk_config.py) reads the committed drop-in before provisioning selects which credential to install. Keep the key in the Run secrets. The local `check` verifies assembly without sending a request. The provisioning probe makes a real request, which can expose a model, credential or routing mismatch before a Run begins.
