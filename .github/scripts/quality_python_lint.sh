#!/usr/bin/env bash
# Purpose: Lint Python using the root Ruff configuration.
# Inputs: The maintained file lists in QUALITY_INPUTS.
# Outputs: Tool diagnostics and a nonzero exit on a violation.
# Side effects: Ruff may update its local cache.

set -euo pipefail

xargs -0 -r ruff check --config pyproject.toml -- <"$QUALITY_INPUTS/python"
