#!/usr/bin/env bash
# Purpose: Lint maintained GitHub Actions workflows.
# Inputs: The maintained file lists in QUALITY_INPUTS.
# Outputs: Tool diagnostics and a nonzero exit on a violation.
# Side effects: None.

set -euo pipefail

xargs -0 -r actionlint <"$QUALITY_INPUTS/workflows"
