---
type: operations task
title: Observe and recover a stalled Run
description: First diagnostics and safe recovery branches for CRUX SDK and ACP Runs, covering service units, logs, trace destinations, persisted state, and passive monitoring limits.
tags: [operations, recovery, observability, sdk, acp]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:36:15.080Z
sources:
  - id: openwiki-source-812445dbf5d79c01a7fca15b
    resource: repo://devops/ec2-workspaces/install-run.sh
  - id: openwiki-source-75940bf53e33552d739e0218
    resource: repo://devops/ec2-workspaces/scaffolds/acp.sh
  - id: openwiki-source-45d733062d0013507a628e31
    resource: repo://devops/ec2-workspaces/scaffolds/sdk.sh
  - id: openwiki-source-1cb6733bc087c3b718307532
    resource: repo://monitoring/service/collection.py
  - id: openwiki-source-eefe27718048f87eb94216cf
    resource: repo://monitoring/service/fleet.py
  - id: openwiki-source-8114a0445d037603a5f6b72e
    resource: repo://monitoring/service/review.py
  - id: openwiki-source-6bd35a0f5cf66e4d79661cc0
    resource: repo://monitoring/service/worker.py
  - id: openwiki-source-89c9e3c0072003cd9f06d775
    resource: repo://monitoring/service/workspace_copy.py
  - id: openwiki-source-1a6697f16c007dfd0b699349
    resource: repo://scaffolds/sdk/crux_scaffold/cli.py
  - id: openwiki-source-30bb6c7975163c79345b4c31
    resource: repo://scaffolds/sdk/crux_scaffold/loop.py
  - id: openwiki-source-3015d4a3b4891575d7ada210
    resource: repo://scaffolds/sdk/crux_scaffold/telemetry.py
  - id: openwiki-source-83c2187a3a31bece4feba4d2
    resource: repo://scaffolds/sdk/tests/test_cli.py
generated: { by: "codex", at: "2026-11-30T22:36:15.080Z" }
---

# Observe and recover a stalled Run

Start on the Box. For an SDK Run, look for a completed iteration in the saved loop state. For ACP, look up the assigned task on the controller. An active gateway can still be waiting for work. See the [Run lifecycle](../architecture/run-lifecycle.md).

## SDK (`openai-agents`)

Inspect the unit, persisted loop state, and workspace before restarting:

```bash
sudo systemctl status crux-sdk-run
sudo journalctl -u crux-sdk-run -n 200 --no-pager
sudo ls -la /srv/crux-run/state /srv/crux-run/run-harness/workspace
sudo cat /srv/crux-run/state/state.json
```

The service runs `python -m crux_scaffold run --drop-in /srv/crux-run/run-harness --state-dir /srv/crux-run/state` from the workspace and logs to journald ([service definition](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/devops/ec2-workspaces/scaffolds/sdk.sh#L123-L152)). Langfuse uses `RUN_SLUG` lowercased as the environment. A clean interruption preserves usage and reruns the unfinished iteration on restart; completed iterations are in `/srv/crux-run/state/state.json`.

Preserve `/srv/crux-run/state` and `/srv/crux-run/run-harness/workspace`, fix any journal-reported config, provider, prompt, or context-limit error, then run:

```bash
sudo systemctl restart crux-sdk-run
```

Do not loop restarts after exit 2 or 3; systemd intentionally prevents retries for configuration errors and early loop-stop exits.

## ACP (`codex` or `claude`)

Inspect the gateway and run root first:

```bash
sudo systemctl status crux-acp-gateway
sudo journalctl -u crux-acp-gateway -n 200 --no-pager
sudo ls -la /srv/crux-run
```

If Codex live tracing is configured, also inspect `crux-codex-live-trace`. ACP stores the controller MCP URL and token in `/srv/crux-run/.mcp.json` and runs `acp-gateway` from `/srv/crux-run` ([gateway setup](https://github.com/sage-princeton/crux-in-a-box/blob/40bbbd1ec11bd3291fdc766a65c512b29814c576/devops/ec2-workspaces/scaffolds/acp.sh#L145-L158)). Codex tracing state is under `/home/ubuntu/.codex`, with sessions in `/home/ubuntu/.codex/sessions`; Claude uses `/home/ubuntu/.claude/hooks/langfuse_hook.py` and `/srv/crux-run/.claude/state`.

Restart a stopped gateway with `sudo systemctl restart crux-acp-gateway`. For an active gateway, check the controller task and recent Langfuse observations before restarting. A restart can interrupt in-flight work.

If monitoring shows an empty trace window, check the Box journal and controller directly.
