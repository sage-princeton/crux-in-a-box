---
type: operation
title: "Check a Run’s network policy"
description: "Apply an optional restriction and verify its effect before the agents start."
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T01:15:23.979Z
sources:
  - id: openwiki-source-aa3469585c75bda7680f1514
    resource: repo://devops/ec2-workspaces/install-network-proxy.sh
  - id: openwiki-source-70a72285dcd6afb7865cbbe4
    resource: repo://devops/ec2-workspaces/network_proxy.py
  - id: openwiki-source-dfd9020a4769d8fb7e33933c
    resource: repo://devops/ec2-workspaces/tests/test_network_proxy.py
generated: { by: "codex", at: "2026-12-04T01:15:23.979Z" }
---

Some research tasks need to exclude particular papers or search results. Set up the Box’s network policy before starting the Run. The [example policy](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/network-policies/inductive-forecasting.toml) shows the format for URL and content rules.

## Install the policy

Stage the [installer](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/install-network-proxy.sh), its adjacent Python proxy and pinned requirements, and the selected policy in an operator-controlled directory on the Box. With the SDK service stopped, run the installer with the policy path. For example:

```sh
sudo bash /operator/install-network-proxy.sh /operator/network-policy.toml
```

## Test the result

Send one permitted request and one request matching a rule through the configured proxy. The [proxy](https://github.com/sage-princeton/crux-in-a-box/blob/c57b57eeb22ee9650ee681ff21ff4ef8fff421c1/devops/ec2-workspaces/network_proxy.py) returns HTTP 403 for a blocked request. Check the result from the account that runs the task before starting the SDK service. If the policy fails to load, inspect the proxy service and correct the policy before launch.

Return to [Deploy a Run](../deploy.md) to start the selected scaffold.
