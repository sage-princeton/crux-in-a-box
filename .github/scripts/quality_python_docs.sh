#!/usr/bin/env bash
# Purpose: Check Python module and definition documentation.
# Inputs: The maintained file lists in QUALITY_INPUTS.
# Outputs: Tool diagnostics and a nonzero exit on a violation.
# Side effects: None.

set -euo pipefail

# Check module presence uniformly, including private and empty modules.
status=0
while IFS= read -r -d '' file; do
  if ! ruff check --isolated --select D100 --stdin-filename module.py --quiet - <"$file"; then
    echo "Module docstring check failed in $file"
    status=1
  fi
done <"$QUALITY_INPUTS/python"
xargs -0 -r docstr-coverage --skip-file-doc --fail-under 100 --verbose 2 -- <"$QUALITY_INPUTS/python" || status=1
xargs -0 -r pydoclint --config pyproject.toml --show-filenames-in-every-violation-message true -- <"$QUALITY_INPUTS/python" || status=1
exit "$status"
