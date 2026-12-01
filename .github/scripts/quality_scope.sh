#!/usr/bin/env bash
# Purpose: Select the tracked first-party files used by repository quality checks.
# Inputs: QUALITY_INPUTS is a fresh directory. BASE_SHA selects the comparison revision (default HEAD^). Pass --all to select files even without a relevant change.
# Outputs: Reports scope changes to Actions when GITHUB_OUTPUT is set.
# Side effects: Writes the base revision and null-delimited input lists to QUALITY_INPUTS.

set -euo pipefail

base="${BASE_SHA:-HEAD^}"
if [[ "$base" =~ ^0+$ ]]; then base=HEAD^; fi
if [[ "${GITHUB_EVENT_NAME:-}" == pull_request ]]; then base=$(git merge-base "$base" HEAD); fi
mkdir -p "$QUALITY_INPUTS"
printf '%s\n' "$base" >"$QUALITY_INPUTS/base"
scope=('*.py' '*.pyi' '*.sh' '*.bash' '.github/workflows/*.yml' '.github/workflows/*.yaml'
  ':(exclude)monitoring/service/**' ':(exclude).github/workflows/monitor-*'
  ':(exclude).github/workflows/monitoring-*' ':(exclude).github/scripts/monitor-service-changed.sh'
  ':(exclude,glob)**/workspace/crtr/**')
for dir in fixtures testdata generated vendor vendored node_modules; do
  scope+=(":(exclude,glob)**/$dir/**")
done
if [[ ${1:-} != --all ]] && git diff --quiet --no-renames "$base" -- "${scope[@]}" pyproject.toml requirements-dev.txt .github/scripts/quality_bash_docs.yml \
  scaffolds/sdk/requirements.txt scaffolds/sdk/pyproject.toml devops/ec2-workspaces/requirements-network-proxy.txt; then
  echo 'Repository quality inputs are unchanged.'
  exit 0
fi
if [[ -n "${GITHUB_OUTPUT:-}" ]]; then echo 'changed=true' >>"$GITHUB_OUTPUT"; fi
mkdir -p "$QUALITY_INPUTS/mypy"
for group in python bash workflows; do : >"$QUALITY_INPUTS/$group"; done
git ls-files -z -- "${scope[@]}" >"$QUALITY_INPUTS/tracked"
while IFS= read -r -d '' file; do
  [[ -f "$file" && ! -L "$file" ]] || continue
  case "$file" in
  *.py | *.pyi)
    group=python
    root=$(dirname "$file")
    while [[ "$root" != . && -f "$root/__init__.py" ]]; do root=$(dirname "$root"); done
    mkdir -p "$QUALITY_INPUTS/mypy/$root"
    printf '%s\0' "$file" >>"$QUALITY_INPUTS/mypy/$root/files"
    ;;
  *.sh | *.bash) group=bash ;;
  *) group=workflows ;;
  esac
  printf '%s\0' "$file" >>"$QUALITY_INPUTS/$group"
done <"$QUALITY_INPUTS/tracked"
