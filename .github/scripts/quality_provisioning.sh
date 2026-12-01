#!/usr/bin/env bash
# Purpose: Check the existing provisioning scripts during the advisory rollout.
# Inputs: Tracked provisioning scripts under devops/ec2-workspaces.
# Outputs: Bash and ShellCheck diagnostics and a nonzero exit on a violation.
# Side effects: None.

set -euo pipefail

scripts=(devops/ec2-workspaces/*.sh devops/ec2-workspaces/scaffolds/*.sh)
for script in "${scripts[@]}"; do bash -n "$script"; done
# SSH expands these arguments locally and the quoted tildes refer to remote paths.
shellcheck -x -e SC2029,SC2088 "${scripts[@]}"
