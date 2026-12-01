#!/usr/bin/env bash
# Purpose: Check Python formatting using the root Ruff configuration.
# Inputs: The maintained file lists in QUALITY_INPUTS.
# Outputs: Tool diagnostics and a nonzero exit on a violation.
# Side effects: Ruff may update its local cache.

set -euo pipefail

xargs -0 -r ruff format --config pyproject.toml --check -- <"$QUALITY_INPUTS/python"
