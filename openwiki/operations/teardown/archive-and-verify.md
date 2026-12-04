---
type: operation
title: "Verify a Run archive before teardown"
description: "Preserve a stopped Run and verify the exact stored version before terminating its Box."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-138fbc22d1200b2763843d64
    resource: repo://devops/ec2-workspaces/archival/archive_store.py
  - id: openwiki-source-c229d5f35c9c83e5211f34c3
    resource: repo://devops/ec2-workspaces/archival/archive_workspace.py
  - id: openwiki-source-1556a15d8d004657102b58a0
    resource: repo://devops/ec2-workspaces/archival/tests/test_run_archive.py
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

An archive is ready for teardown after verification succeeds against the receipt printed by upload. Plan for this while the Box, its SSH alias and its workspace are still available. Keep the staging directory private.

## Preview the copy

From `devops/ec2-workspaces/archival`, set `config` to the per-Run configuration, `plan` to its archive plan, and `stage` to a private staging directory. With an explicit AWS profile and the Run’s region, use the [archive command](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/archival/archive_workspace.py) to preview what will be copied.

```sh
python archive_workspace.py copy "$config" --plan "$plan" --dry-run
```

The plan names results that must exist and be nonempty. Check the preview and available disk space. Stop the Run and live trace writers before the actual copy, and keep them stopped through verification. The copy includes workspace Git history and available SDK conversation stores, including SQLite sidecars.

## Upload and verify the stored version

```sh
python archive_workspace.py copy "$config" "$stage" --plan "$plan"
python archive_workspace.py upload "$config" "$stage"
```

Upload scans the staged material for secrets. If it reports a finding, address it in the private stage and retry. Once upload prints a receipt URI, set `receipt` to that URI and run `python archive_workspace.py verify "$config" "$receipt"`. Verification downloads the recorded version and checks its digest, file manifest and required paths. See the [archive implementation](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/archival/archive_store.py) and [behavior tests](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/archival/tests/test_run_archive.py).

After successful verification, return to [Tear down a Run](../teardown.md).
