#!/usr/bin/env bash
# Build the shared scanner image from an allowlisted pipeline source context.
set -euo pipefail

if (( $# > 1 )); then
  printf 'Usage: bash %s [image-tag|--list-context]\n' "$0" >&2
  exit 2
fi
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

# The shared image is only useful once all three module entrypoints are present.
for phase in phase1_submit phase2_webhook phase3_process; do
  if [[ ! -f phases/$phase/__main__.py ]]; then
    printf 'Missing scanner phase entrypoint: phases/%s/__main__.py\n' "$phase" >&2
    exit 1
  fi
done

# Emit only source paths the shared Dockerfile needs; never archive a directory.
context_files() {
  printf '%s\n' Dockerfile requirements.txt phases/__init__.py
  find . -maxdepth 1 -type f ! -name '.*' \( -name '*.py' -o -name '*.sql' \) -print
  find phases/phase1_submit phases/phase2_webhook phases/phase3_process -type f -name '*.py' \
    ! -path '*/.*/*' ! -path '*/tests/*' ! -name '.*' ! -name 'test_*.py' -print
  find scan_catalog/shared scan_catalog/runs scan_catalog/rubrics -maxdepth 1 -type f ! -name '.*' -name '*.md' -print
  find scan_prompts -maxdepth 1 -type f ! -name '.*' -name '*.md' -print
  printf '%s\n' dbt/dbt_project.yml dbt/profiles.yml scanner_dbt/dbt_project.yml scanner_dbt/profiles.yml
  find dbt/macros dbt/models dbt/tests scanner_dbt/tests -type f ! -path '*/.*/*' ! -name '.*' \
    \( -name '*.sql' -o -name '*.py' -o -name '*.yml' \) -print
}

# Collect paths first so a missing source directory stops the build before calling Docker.
files=$(context_files | LC_ALL=C sort -u)
while IFS= read -r path; do
  if [[ ! -f $path || -L $path ]]; then
    printf 'Build input is not a regular source file: %s\n' "$path" >&2
    exit 1
  fi
done <<< "$files"
if [[ ${1:-} == --list-context ]]; then
  printf '%s\n' "$files"
else
  # Use a directory context: OrbStack's buildx interprets a stdin tar as a Dockerfile on some macOS versions.
  stage_dir=$(mktemp -d "${TMPDIR:-/tmp}/crux-scanner-build.XXXXXXXX")
  trap 'find "$stage_dir" -depth -delete' EXIT
  while IFS= read -r path; do
    mkdir -p "$stage_dir/$(dirname "$path")"
    cp "$path" "$stage_dir/$path"
  done <<< "$files"
  docker build --tag "${1:-crux-scanner:local}" "$stage_dir"
fi