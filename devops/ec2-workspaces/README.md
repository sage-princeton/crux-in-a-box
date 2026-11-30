# Run Box deployment

Use `make-new-workspace.sh` to prepare an SDK or ACP Box. The [deployment guide](../../openwiki/operations/deploy.md) covers inputs, shared resources and how to start a Run. Follow the [teardown guide](../../openwiki/operations/teardown.md) when the Run finishes.

## Development

After installing the [shared check tools](../../README.md#development), run from
the repository root:

```sh
python -m pytest -q devops/ec2-workspaces/tests
python -m unittest discover -s devops/ec2-workspaces -p 'test_*.py'
shellcheck -x -e SC2029,SC2088 devops/ec2-workspaces/*.sh devops/ec2-workspaces/scaffolds/*.sh
```

Exercise installation, configuration and explicit Run start in ciab-devenv with
your selected source worktree and task inputs.
