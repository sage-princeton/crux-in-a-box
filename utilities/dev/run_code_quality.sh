#!/usr/bin/env bash
# Purpose: Run the repository quality checks locally in CI order or apply safe automatic fixes.
# Inputs: Optional --fix and a base revision (default origin/main).
# Outputs: Diagnostics for each check and a nonzero exit if a check fails.
# Side effects: Removes temporary input lists on exit. Fix mode rewrites maintained sources.

set -euo pipefail

mode=check
if [[ "${1:-}" == --fix ]]; then
  mode=fix
  shift
fi
if [[ $# -gt 1 || ${1:-} == -* ]]; then
  echo "Usage: $0 [--fix] [base-revision]" >&2
  exit 2
fi

cd "$(dirname "${BASH_SOURCE[0]}")/../.."
BASE_SHA=$(git merge-base "${1:-origin/main}" HEAD)
QUALITY_INPUTS=$(mktemp -d)
export BASE_SHA QUALITY_INPUTS
trap 'rm -rf "$QUALITY_INPUTS"' EXIT
scripts=.github/scripts
if [[ $mode == fix ]]; then
  "$scripts/quality_scope.sh" --all
  xargs -0 -r ruff check --config pyproject.toml --fix --no-unsafe-fixes --exit-zero -- <"$QUALITY_INPUTS/python"
  xargs -0 -r ruff format --config pyproject.toml -- <"$QUALITY_INPUTS/python"
  xargs -0 -r shfmt -ln bash -i 2 -w <"$QUALITY_INPUTS/bash"
  exit 0
fi

"$scripts/quality_scope.sh"
status=0
"$scripts/quality_whitespace.sh" || status=1
if [[ -f "$QUALITY_INPUTS/tracked" ]]; then
  checks=(provisioning python_format python_lint python_types python_docs bash_format shellcheck bash_docs workflows complexity)
  for check in "${checks[@]}"; do
    printf '\nRunning %s\n' "quality_$check.sh"
    "$scripts/quality_$check.sh" || status=1
  done
fi
exit "$status"
