#!/usr/bin/env bash
# Purpose: Report Python and Bash complexity regressions and exercise the comparison tests.
# Inputs: The maintained file lists in QUALITY_INPUTS.
# Outputs: Warnings for increased scores above ten and the pytest result.
# Side effects: Appends warnings to the Actions summary when available and runs pytest.

set -euo pipefail

python .github/scripts/quality_complexity.py "$(<"$QUALITY_INPUTS/base")" "$QUALITY_INPUTS/python" "$QUALITY_INPUTS/bash"
python -m pytest -q .github/scripts/test_quality_complexity.py
