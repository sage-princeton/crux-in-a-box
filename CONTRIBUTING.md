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

Run the repository quality checks from your branch:

```sh
utilities/dev/run_code_quality.sh
```

The wrapper runs the same check scripts in the same order as CI and reports failures after running them all. It compares your working tree with the merge base of `origin/main` and `HEAD`. For a stacked change, pass its parent branch as the argument. Mypy checks each independent import root separately. An increase in function complexity above ten produces a warning.

The required repository job fails on formatting, lint, typing and documentation findings. To defer a specific diagnostic, identify the cleanup issue in a comment at that line. The tools support native rule-specific `# noqa: CODE`, `# type: ignore[code]`, the docstr-coverage excuse above a definition, `# shellcheck disable=SCnnnn` immediately above a command, and `# ast-grep-ignore: rule` immediately above the reported Bash declaration or first statement. Reviewers check whether the exception is justified and narrow enough. Remove the directive and its ticket comment together when fixing the finding.

To reproduce the mechanical fixes, run `utilities/dev/run_code_quality.sh --fix` with the same base. This applies safe Ruff fixes, then Ruff formatting, then shfmt. Run the wrapper again to see the remaining findings.

Give each Python module, class and function a docstring. Use reStructuredText fields such as `:param name:`, `:returns:`, and `:raises ValueError:` where applicable. Document side effects in the summary. Give each Bash script and function a comment block:

```bash
# Purpose: Save the selected run ID.
# Inputs: The run ID as the first argument.
# Outputs: None.
# Side effects: Writes current-run.txt.
```

Open draft PRs with an issue link and test evidence. Stack dependent revisions so reviewers can test each change separately.

## Documentation changes

[Start the local wiki reader](README.md#read-the-wiki) to review the guides for this checkout. Follow the [authoring brief](openwiki/INSTRUCTIONS.md) when a change affects a public interface or an operator’s task. For an SDK extension, [check the smoke example](openwiki/overview/getting-started.md) and follow [Add a gate or extension](openwiki/configuration/extend.md).

The [public GitHub Pages wiki](https://sage-princeton.github.io/crux-in-a-box/) is the intended location after the pilot is adopted.
