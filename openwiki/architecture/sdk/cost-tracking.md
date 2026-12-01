---
type: architecture
title: "Cost tracking"
description: "Find token usage, model spend and attributed infrastructure costs."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:37:30.822Z
sources:
  - id: openwiki-source-bacf68ca73f0c0240b0a97c9
    resource: repo://scaffolds/sdk/crux_scaffold/experiment_api.py
  - id: openwiki-source-9191d08f30ddeb09849aceb3
    resource: repo://scaffolds/sdk/crux_scaffold/external_resources.py
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-50fa9f1d5b6190d010da43ed
    resource: repo://scaffolds/sdk/crux_scaffold/resources.py
  - id: openwiki-source-5f6230d62e0bd8106b4b9cf7
    resource: repo://scaffolds/sdk/crux_scaffold/tools.py
  - id: openwiki-source-6aa12af0b7c0bc789c7ad177
    resource: repo://scaffolds/sdk/crux_scaffold/usage.py
  - id: openwiki-source-930704eb64a08fad0bf14893
    resource: repo://scaffolds/sdk/crux_scaffold/workspace.py
  - id: openwiki-source-eb0f6f1c3f412736bada6437
    resource: repo://scaffolds/sdk/tests/test_budget_context.py
  - id: openwiki-source-1e076869ac1343075156c754
    resource: repo://scaffolds/sdk/tests/test_external_resources.py
  - id: openwiki-source-a48697dc9d474f76f0ca7d56
    resource: repo://scaffolds/sdk/tests/test_resources.py
generated: { by: "codex", at: "2026-12-01T00:37:30.822Z" }
---

Start with the quantity you need. Token consumption is available inside the Run. Dollar costs come from the configured resource providers and can arrive later.

| Source | What the scaffold can report |
| --- | --- |
| SDK inference | The [usage ledger](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/usage.py) records requests and token usage by source. The `langfuse` resource queries the configured cost endpoint for reported model tokens and dollars. The budget uses the larger of local and reported token totals to avoid double-counting. |
| OpenRouter experiments | The [experiment provider](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/experiment_api.py) uses a separate credential and records receipts by generation ID. It compares receipt totals with provider usage and uses the larger amount to calculate remaining experiment credit. Exhausting this credit stops new experiment submissions. The scaffold can continue working. |
| Runpod | The [Runpod provider](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/external_resources.py) discovers resources for the Run, remembers their IDs, and reports attributed billing, including GPU, CPU and disk costs. Refresh while a short-lived pod still exists so discovery can associate it with the Run. Billing can lag. |
| AWS compute | The same module queries Cost Explorer for the Run’s cost-allocation tag and obtains live instance counts separately. Billed dollars can lag by more than a day. |

The [resource monitor](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/scaffolds/sdk/crux_scaffold/resources.py) keeps the last successful snapshot and distinguishes stale or unavailable measurements from zero. Resources are reported separately because costs may overlap. The loop checks `max_total_tokens`, `max_wall_seconds` and model dollars between iterations. `max_cost_usd` uses the configured `budget.model_resource`. A Runpod bill does not automatically consume that model-dollar allowance.
