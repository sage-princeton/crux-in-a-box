#!/usr/bin/env bash
# Purpose: Check Bash syntax and formatting.
# Inputs: The maintained file lists in QUALITY_INPUTS.
# Outputs: Tool diagnostics and a nonzero exit on a violation.
# Side effects: None.

set -euo pipefail

xargs -0 -r -n1 bash -n <"$QUALITY_INPUTS/bash"
xargs -0 -r shfmt -ln bash -i 2 -d <"$QUALITY_INPUTS/bash"
