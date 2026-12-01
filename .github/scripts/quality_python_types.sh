#!/usr/bin/env bash
# Purpose: Type-check each independent Python import root with mypy.
# Inputs: The maintained file lists in QUALITY_INPUTS.
# Outputs: Tool diagnostics and a nonzero exit on a violation.
# Side effects: Stores a mypy cache for each import root in QUALITY_INPUTS.

set -euo pipefail

status=0
while IFS= read -r -d '' group; do
  xargs -0 mypy --config-file pyproject.toml --cache-dir "${group%/files}/cache" -- <"$group" || status=1
done < <(find "$QUALITY_INPUTS/mypy" -name files -type f -print0)
exit "$status"
