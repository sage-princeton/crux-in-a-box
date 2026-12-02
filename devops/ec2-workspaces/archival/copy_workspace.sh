#!/usr/bin/env bash
# Purpose: Copy a stopped workspace into the operator’s private stage.
# Inputs: Run SSH alias, stage directory, and rsync exclusions.
# Outputs: a nonzero exit status on failure.
# Side effects: Reads the source over SSH and writes run files and provenance to the stage.

set -euo pipefail
umask 077
slug=$1
stage=$2
shift 2

# Purpose: Check that the source workspace’s known systemd writers are stopped.
# Inputs: Run SSH alias in slug.
# Outputs: Nonzero exit status for active writers or an unexpected systemd response.
# Side effects: Queries systemd over SSH.
check_stopped() {
  ssh -o BatchMode=yes -- "$slug" 'for unit in crux-sdk-run crux-acp-gateway crux-codex-live-trace; do
    state=$(systemctl is-active "$unit")
    case "$state" in inactive|failed|unknown) ;; *) exit 1 ;; esac
  done'
}

check_stopped
transfer=(-rlpt -e 'ssh -o BatchMode=yes' "$@")
rsync "${transfer[@]}" --delete -- "$slug:/srv/crux-run/" "$stage/run/"
# Compare the source and destination after the transfer, including deletions.
changes=$(rsync "${transfer[@]}" --dry-run --checksum --itemize-changes --devices --specials --delete -- "$slug:/srv/crux-run/" "$stage/run/")
[[ -z "$changes" ]] || {
  echo "The workspace changed during copy." >&2
  exit 1
}
rsync -rt -e 'ssh -o BatchMode=yes' --include=/crux-provision.json --include=/crux-source.json \
  --exclude='*' -- "$slug:/etc/" "$stage/provenance/"
check_stopped
