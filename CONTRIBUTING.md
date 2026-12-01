# Contributing

Install Python 3.12 and create a virtual environment. From the repository root:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt -r scaffolds/sdk/requirements.txt -r devops/ec2-workspaces/requirements-network-proxy.txt
```

On Linux ARM64, install the [actionlint 1.7.12 Linux ARM64 release](https://github.com/rhysd/actionlint/releases/tag/v1.7.12) and [ShellCheck 0.11.0 Linux aarch64 release](https://github.com/koalaman/shellcheck/releases/tag/v0.11.0) on your `PATH`. Compare their downloaded archives with the upstream release checksums. The Python wrappers supply these binaries on the hosted x86 runner.

## Check a change

Run `python -m pytest -q -rs`. The [Quality workflow](.github/workflows/quality.yml) has named steps for each check. It selects tracked first-party Python and Bash files and repository workflows. Monitoring service code and workflows, vendored research, generated output and fixtures have separate ownership.

From a changed branch, the following runs the **same step bodies locally** with the Git merge base of your branch and main. Use Bash and the installed development requirements. PyYAML is installed with docstr-coverage.

```sh
set -o pipefail
export QUALITY_INPUTS="$(mktemp -d)/quality-inputs"
export GITHUB_OUTPUT="$(mktemp)" BASE_SHA=origin/main GITHUB_EVENT_NAME=pull_request
export BASE="$(git merge-base "$BASE_SHA" HEAD)"
quality_step() {
  python -c 'import sys, yaml; steps = yaml.safe_load(open(".github/workflows/quality.yml"))["jobs"]["repository-quality"]["steps"]; print(next(step["run"] for step in steps if step.get("name") == sys.argv[1]))' "$1" | bash -eo pipefail
}
quality_step 'Select maintained files'
if test -d "$QUALITY_INPUTS"; then
  (set -e
  for check in 'Python formatting' 'Python lint' 'Python types' 'Python docstrings' 'Bash format and syntax' 'ShellCheck' 'Bash docblocks' 'Workflow lint' 'Complexity changes'; do
    quality_step "$check"
  done)
fi
```

For a single edit, run tools directly, for example `ruff format --check path.py`, `ruff check path.py`, `shellcheck -x path.sh`, or `actionlint .github/workflows/quality.yml`. The typing step runs mypy separately for independent import roots so harnesses can use the same module names. Increasing a function’s complexity above ten emits a warning.

With the workflow file lists above, reproduce the mechanical changes:

```sh
xargs -0 ruff check --config pyproject.toml --fix --no-unsafe-fixes --exit-zero -- < "$QUALITY_INPUTS/python"
xargs -0 ruff format --config pyproject.toml -- < "$QUALITY_INPUTS/python"
xargs -0 shfmt -ln bash -i 2 -w < "$QUALITY_INPUTS/bash"
```

Give each Python module, class and function a docstring. Use reStructuredText fields such as `:param name:`, `:returns:`, and `:raises ValueError:` where applicable. Document side effects in the summary. Give each Bash script and function a comment block:

```bash
# Purpose: Save the selected run ID.
# Inputs: The run ID as the first argument.
# Outputs: None.
# Side effects: Writes current-run.txt.
```

Open draft PRs with an issue link and test evidence. Stack dependent revisions so reviewers can test each change separately.
