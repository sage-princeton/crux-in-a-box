---
type: operation
title: "Manage an ongoing Run"
description: "Inspect progress, diagnose a stop and resume work."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-812445dbf5d79c01a7fca15b
    resource: repo://devops/ec2-workspaces/install-run.sh
  - id: openwiki-source-75940bf53e33552d739e0218
    resource: repo://devops/ec2-workspaces/scaffolds/acp.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
  - id: openwiki-source-1a6697f16c007dfd0b699349
    resource: repo://scaffolds/sdk/crux_scaffold/cli.py
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-e010eb5a1262eb593b194f88
    resource: repo://scaffolds/sdk/crux_scaffold/steering.py
  - id: openwiki-source-83c2187a3a31bece4feba4d2
    resource: repo://scaffolds/sdk/tests/test_cli.py
  - id: openwiki-source-d891b1dfb23231ead32963ee
    resource: repo://scaffolds/sdk/tests/test_loop.py
  - id: openwiki-source-a6f774249e602aac5c58dbf8
    resource: repo://scaffolds/sdk/tests/test_steering.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

First identify which scaffold owns the task. Connect to the Run Box using the SSH alias printed during [deployment](deploy.md).

**SDK.** Inspect the service, journal and actual saved progress:

```sh
sudo systemctl status crux-sdk-run
sudo journalctl -u crux-sdk-run -n 200 --no-pager
sudo ls -la /srv/crux-run/state /srv/crux-run/run-harness/workspace
sudo cat /srv/crux-run/state/state.json
```

Compare the saved phase, iteration and gate results with workspace output. Preserve both the state and workspace before trying recovery. For an exit of 2 or 3, resolve the reported configuration, budget or iteration issue, then use `sudo systemctl restart crux-sdk-run` when ready. The [installed unit](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-workspaces/scaffolds/sdk.sh) and [restart policy](../architecture/sdk/host-environment.md) explain why a crash and a rejected input behave differently.

**ACP.** Run `sudo systemctl status crux-acp-gateway` and `sudo journalctl -u crux-acp-gateway -n 200 --no-pager`. Check the assigned task in AgentRQ and the [agent’s monitoring mode](../architecture/acp/monitoring.md). Restart a stopped gateway after correcting its connection. For an active gateway, determine whether a turn is in progress before interrupting it.

For an SDK Run that needs direction while it is healthy, use [steering](../architecture/sdk/steering.md).
