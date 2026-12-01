#!/usr/bin/env bash
# Purpose: Check changed lines for whitespace errors outside the monitoring service.
# Inputs: The base revision recorded in QUALITY_INPUTS.
# Outputs: Git diagnostics and a nonzero exit on a violation.
# Side effects: None.

set -euo pipefail

git diff --check "$(<"$QUALITY_INPUTS/base")" -- . ':(exclude)monitoring/service/**' \
  ':(exclude).github/workflows/monitor-*' ':(exclude).github/workflows/monitoring-*' \
  ':(exclude).github/scripts/monitor-service-changed.sh'
