---
type: architecture
title: "Host environment"
description: "Determine whether systemd restarts a stopped SDK Run."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-01T00:29:24.266Z
sources:
  - id: openwiki-source-f422e000d6a2f6114e8cec89
    resource: repo://devops/ec2-workspaces/agent-config.sh
  - id: openwiki-source-595942567f0e4a3e821dfdce
    resource: repo://devops/ec2-workspaces/configure-run.sh
  - id: openwiki-source-752ec192b90fbecd5bf0c4d2
    resource: repo://devops/ec2-workspaces/provision-workspace-aws-resources.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
  - id: openwiki-source-e03c9cd329868689a36fdf4c
    resource: repo://devops/ec2-workspaces/test_sdk_config.py
  - id: openwiki-source-e3120860a4c05c8d9fdd1f58
    resource: repo://devops/ec2-workspaces/tests/test_sdk_sandbox.py
  - id: openwiki-source-1a6697f16c007dfd0b699349
    resource: repo://scaffolds/sdk/crux_scaffold/cli.py
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
generated: { by: "codex", at: "2026-12-01T00:29:24.266Z" }
---

Provisioning installs `crux-sdk-run.service` and leaves it stopped until the operator has prepared the inputs. The [unit definition](https://github.com/sage-princeton/crux-in-a-box/blob/f843955f0609d979ba7a107ec3f7c8beb862fffa/devops/ec2-workspaces/scaffolds/sdk.sh) runs as the configured Run user with the drop-in’s workspace as its working directory. It loads the environment file and invokes the scaffold through `run_provision.py exec` with the installed manifest. The harness is under `/srv/crux-run/run-harness` and checkpoint state is under `/srv/crux-run/state`.

| Process outcome | What systemd does |
| --- | --- |
| Exit 0 (loop complete), 130 or 143 (handled interrupt or termination) | Treats the exit as successful and leaves the service stopped. |
| Exit 2 (invalid configuration, context limit or rejected model request) | Suppresses automatic restart. Fix the input or configuration first. |
| Exit 3 (loop stopped early) | Suppresses automatic restart. Inspect the budget, iteration limit and gate feedback. |
| Other failure covered by `Restart=on-failure` | Attempts restart after 30 seconds. The scaffold loads its saved state. |

Inspect `sudo systemctl status crux-sdk-run` and the [journal](monitoring-telemetry.md) before starting it again. A restart resumes from the last saved loop decision. An interrupted iteration can repeat work in an already modified workspace.
