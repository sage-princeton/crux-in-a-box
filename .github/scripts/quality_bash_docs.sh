#!/usr/bin/env bash
# Purpose: Check Bash script and function docblocks.
# Inputs: The maintained file lists in QUALITY_INPUTS.
# Outputs: Tool diagnostics and a nonzero exit on a violation.
# Side effects: None.

set -euo pipefail

[[ -s "$QUALITY_INPUTS/bash" ]] || exit 0
while IFS= read -r -d '' file; do
  if ! grep -q '[^[:space:]]' "$file"; then
    echo "$file needs a Bash file docblock"
    exit 1
  fi
done <"$QUALITY_INPUTS/bash"
xargs -0 ast-grep scan --rule .github/scripts/quality_bash_docs.yml --report-style short -- <"$QUALITY_INPUTS/bash"
