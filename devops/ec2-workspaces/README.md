# Run Box deployment

Use the [deployment guide](../../openwiki/operations/deploy.md) to prepare an SDK or ACP Box. The [software manifest](../../openwiki/configuration/drop-in/software-manifest.md) declares extra dependencies. For a Run with restricted sources, [check its network policy](../../openwiki/operations/deploy/network-policy.md) before launch.

[Archive and verify the results](archival/README.md) before following the [teardown guide](../../openwiki/operations/teardown.md).

## Development

After installing the [shared check tools](../../README.md#development), run from
the repository root:

```sh
python -m pytest -q devops/ec2-workspaces
shellcheck -x -e SC2029,SC2088 devops/ec2-workspaces/*.sh devops/ec2-workspaces/scaffolds/*.sh
```

Exercise installation, configuration and explicit Run start in ciab-devenv with
your selected source worktree and task inputs.
