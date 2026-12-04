---
type: architecture
title: "Host environment"
description: "Determine whether systemd restarts a stopped SDK Run."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
  - id: openwiki-source-1a6697f16c007dfd0b699349
    resource: repo://scaffolds/sdk/crux_scaffold/cli.py
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

Provisioning installs `crux-sdk-run.service` and leaves it stopped until the operator has prepared the inputs. The [unit definition](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/scaffolds/sdk.sh) runs as the configured Run user with the drop-in’s workspace as its working directory. It loads the environment file and invokes the scaffold through `run_provision.py exec` with the installed manifest. The harness is under `/srv/crux-run/run-harness` and checkpoint state is under `/srv/crux-run/state`.

| Process outcome | What systemd does |
| --- | --- |
| Exit 0 (loop complete), 130 or 143 (handled interrupt or termination) | Treats the exit as successful and leaves the service stopped. |
| Exit 2 (invalid configuration, context limit or rejected model request) | Suppresses automatic restart. Fix the input or configuration first. |
| Exit 3 (loop stopped early) | Suppresses automatic restart. Inspect the budget, iteration limit and gate feedback. |
| Other failure covered by `Restart=on-failure` | Attempts restart after 30 seconds. The scaffold loads its saved state. |

Inspect `sudo systemctl status crux-sdk-run` and the [journal](monitoring-telemetry.md) before starting it again. A restart resumes from the last saved loop decision. An interrupted iteration can repeat work in an already modified workspace.
