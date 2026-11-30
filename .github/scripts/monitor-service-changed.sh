#!/usr/bin/env bash
# Print whether a Git revision range changes the monitoring service. Propagate invalid ranges.
set -eu
if git diff --no-ext-diff --no-renames --quiet "${1:?expected Git revision range}" -- monitoring/service/; then
    echo false
else
    result=$?
    if [ "$result" -ne 1 ]; then exit "$result"; fi
    echo true
fi
