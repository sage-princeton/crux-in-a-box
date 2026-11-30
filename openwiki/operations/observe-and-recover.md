---
type: operations task
title: Observe and recover a stalled Run
description: Where to look first when a CRUX Run stalls, with scaffold-specific systemd units, logs, trace destinations, persisted state, and safe recovery actions for SDK and ACP boxes.
tags: [operations, recovery, observability, sdk, acp]
verified:
  - by: openwiki/0.9.0
    at: 2026-11-30T22:14:59.752Z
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
generated: { by: "openwiki/0.9.0", at: "2026-11-30T22:14:59.752Z" }
---

# Observe and recover a stalled Run

**Reader question:** Where do I look first when a Run stalls, and what recovery action is safe for each scaffold?

**Direct answer:** Start on the Box with the scaffold’s real unit and persisted workspace, but treat readiness checks as plumbing only. SDK `check`, `probe`, and service installation prove configuration, model, sandbox, and Langfuse access; they do not prove the loop advanced. ACP `crux-acp-gateway.service` being active means the gateway can receive AgentRQ tasks; it does not prove the task made progress.

## First diagnostic and safe recovery

**SDK (`openai-agents`).** Inspect the run unit and loop state:

```bash
sudo systemctl status crux-sdk-run
sudo journalctl -u crux-sdk-run -n 200 --no-pager
sudo ls -la /srv/crux-run/state /srv/crux-run/run-harness/workspace
sudo cat /srv/crux-run/state/state.json
```

Traces go to Langfuse with environment `RUN_SLUG` lowercased; the service runs `python -m crux_scaffold run --drop-in /srv/crux-run/run-harness --state-dir /srv/crux-run/state`. A clean stop preserves usage and causes the unfinished iteration to rerun on restart, while completed iterations are saved in `state.json`. Safe recovery is therefore to preserve `/srv/crux-run/state` and the workspace, fix any configuration or input error shown in the journal, then resume with:

```bash
sudo systemctl restart crux-sdk-run
```

**Failure branch:** if the journal reports a configuration/model request/context-limit error, do not keep restarting; repair the drop-in, prompt, provider, or context issue first because systemd intentionally avoids retrying those exits.

**ACP (`codex` or `claude`).** Inspect the gateway before touching it:

```bash
sudo systemctl status crux-acp-gateway
sudo journalctl -u crux-acp-gateway -n 200 --no-pager
sudo ls -la /srv/crux-run
```

For Codex live tracing also check:

```bash
sudo systemctl status crux-codex-live-trace
sudo journalctl -u crux-codex-live-trace -n 100 --no-pager
```

The gateway works in `/srv/crux-run` and reads `.mcp.json` for the AgentRQ controller workspace. Codex traces use `/home/ubuntu/.codex/langfuse.json`, sessions under `/home/ubuntu/.codex/sessions`, and optionally `crux-codex-live-trace`; Claude traces use the standalone Stop hook and `/srv/crux-run/.claude/state`. If the gateway is down, restart it. If it is active but the Run appears stalled, first inspect AgentRQ/controller task state and Langfuse recency or coverage gaps; restarting an active ACP gateway can cut off an in-flight task, so only restart after the controller task is recovered, requeued, or known idle.
