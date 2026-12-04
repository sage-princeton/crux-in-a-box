---
type: operation
title: "Declare software for a Run"
description: "Install a task dependency on the Box and check that the agent can use it."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-639f834374d47b1e4db1d65c
    resource: repo://devops/ec2-workspaces/provision.json.example
  - id: openwiki-source-92e4715b07273abc5d77adf5
    resource: repo://devops/ec2-workspaces/run_provision.py
  - id: openwiki-source-65b8766c3ca1a8440a049ae7
    resource: repo://devops/ec2-workspaces/tests/test_run_provision.py
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

For a task that needs a program beyond the base Box installation, put `provision.json` beside the drop-in’s `scaffold.toml`. A Run that needs no extra software can omit this file. The [working manifest](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/provision.json.example) installs a PDF utility and checks that its command is available.

## Declare the dependency

For an operating-system package, list it under `apt_packages` and add a check that uses the executable. For example:

```json
{
  "version": 1,
  "apt_packages": ["poppler-utils"],
  "checks": [{"name": "pdf-text", "argv": ["pdftotext", "-v"]}]
}
```

For a downloaded binary, use a named `tools` entry with its HTTPS URL and SHA-256 digest. The example also shows how to select one member from a downloaded archive.

## Check the manifest

From the repository root, run `python3 devops/ec2-workspaces/run_provision.py validate --manifest /path/to/provision.json`. This checks the declaration. During provisioning, the [installer and checks](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/run_provision.py) install the requested software and execute the declared argument lists. A failing check names the dependency, so the operator can correct the manifest before starting agent work.

Continue with [Configure a Run](../drop-in.md) to connect the software to the task and its workspace.
