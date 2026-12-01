#!/usr/bin/env bash
# TODO(AE-395): document the Bash contract.
# ast-grep-ignore: bash-file-doc
set -euo pipefail

# Create an AgentRQ workspace over SSH and return its credentials as JSON.
#
# Usage:
#   ./bootstrap-workspace.sh <ssh-alias> <name> [description]
#   ./bootstrap-workspace.sh --list <ssh-alias>
#   ./bootstrap-workspace.sh --token <ws-id> <ssh-alias>
#
# Requests use AGENTRQ_DOMAIN to match host routing and the session cookie.
# Workspace creation requires a {"workspace": {...}} payload.
# MCP URLs use /mcp/<workspace-id>?token=<token> without a subdomain.
#
# Tokens expire after 365 days; --token issues a fresh token.
# Stdout contains {"id": "...", "token": "...", "mcp_url": "..."}.
# Treat stdout as secret. Progress messages go to stderr.

# TODO(AE-395): document the Bash contract.
# ast-grep-ignore: bash-docblock
info() { printf "\033[1;34m▸ %s\033[0m\n" "$*" >&2; }
# TODO(AE-395): document the Bash contract.
# ast-grep-ignore: bash-docblock
ok() { printf "\033[1;32m✓ %s\033[0m\n" "$*" >&2; }
# TODO(AE-395): document the Bash contract.
# ast-grep-ignore: bash-docblock
die() {
  printf "\033[1;31m✗ %s\033[0m\n" "$*" >&2
  exit 1
}

LIST=0
TOKEN_FOR=""
case "${1:-}" in
--list)
  LIST=1
  shift
  ;;
--token)
  TOKEN_FOR="${2:-}"
  [ -n "$TOKEN_FOR" ] || die "--token needs a workspace id"
  shift 2
  ;;
esac

SSH_ALIAS="${1:-}"
[ -n "$SSH_ALIAS" ] ||
  die "Usage: $0 <ssh-alias> <name> [description] | --list <ssh-alias> | --token <ws-id> <ssh-alias>"
shift || true
WS_NAME="${1:-}"
WS_DESC="${2:-}"
[ "$LIST" = 1 ] || [ -n "$TOKEN_FOR" ] || [ -n "$WS_NAME" ] || die "Need a workspace name"

AGENTRQ_PORT=2026

# Run requests on the controller using its configured hostname.
REMOTE=$(
  cat <<'REMOTE_SCRIPT'
set -euo pipefail
ENV_FILE=/srv/agentrq/agentrq.env
ROOT_TOKEN="$(sudo grep '^AGENTRQ_AUTH_ROOT_ACCESS_TOKEN=' "$ENV_FILE" | cut -d= -f2-)"
DOMAIN="$(sudo grep '^AGENTRQ_DOMAIN=' "$ENV_FILE" | cut -d= -f2-)"
[ -n "$ROOT_TOKEN" ] || { echo "no root token in $ENV_FILE" >&2; exit 1; }
[ -n "$DOMAIN" ] || { echo "no AGENTRQ_DOMAIN in $ENV_FILE" >&2; exit 1; }

BASE="http://${DOMAIN}:${PORT}/api/v1"
JAR="$(mktemp)"; trap 'rm -f "$JAR"' EXIT

code=$(curl -sS -c "$JAR" -o /dev/null -w '%{http_code}' -X POST \
  -H 'Content-Type: application/json' \
  -d "$(printf '{"rootToken":"%s"}' "$ROOT_TOKEN")" \
  "$BASE/auth/root/login")
[ "$code" = "200" ] || { echo "root login failed with HTTP $code" >&2; exit 1; }

# Prove the cookie actually round-trips before relying on it; a 200 login
# with an unusable cookie is the failure mode this guards.
who=$(curl -sS -b "$JAR" -o /dev/null -w '%{http_code}' "$BASE/auth/user")
[ "$who" = "200" ] || { echo "logged in but session cookie is not accepted (HTTP $who) — check AGENTRQ_DOMAIN matches the host being dialled" >&2; exit 1; }

if [ "$LIST" = "1" ]; then
  curl -sS -b "$JAR" "$BASE/workspaces"
  exit 0
fi

emit_token() {
  ws="$1"
  tok=$(curl -sS -b "$JAR" "$BASE/workspaces/${ws}/token")
  TOKEN=$(printf '%s' "$tok" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("token",""))')
  [ -n "$TOKEN" ] || { echo "no token returned for $ws: $tok" >&2; exit 1; }
  WS_ID="$ws" TOKEN="$TOKEN" DOMAIN="$DOMAIN" PORT="$PORT" python3 -c '
import base64, json, os, time
tok = os.environ["TOKEN"]
# Surface the expiry: these are JWTs, and a silently expired token looks
# exactly like a misconfigured gateway.
exp = None
try:
    p = tok.split(".")[1]
    p += "=" * (-len(p) % 4)
    exp = json.loads(base64.urlsafe_b64decode(p)).get("exp")
except Exception:
    pass
out = {
    "id": os.environ["WS_ID"],
    "token": tok,
    # Path form, NOT the subdomain mcpUrl the API returns: that one is
    # NXDOMAIN inside a VPC.
    "mcp_url": "http://%s:%s/mcp/%s?token=%s" % (
        os.environ["DOMAIN"], os.environ["PORT"], os.environ["WS_ID"], tok),
}
if exp:
    out["token_expires_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(exp))
    out["token_expires_in_days"] = round((exp - time.time()) / 86400, 1)
print(json.dumps(out))'
}

if [ -n "$TOKEN_FOR" ]; then
  emit_token "$TOKEN_FOR"
  exit 0
fi

body=$(WS_NAME="$WS_NAME" WS_DESC="$WS_DESC" WORKDIR="$WORKDIR" python3 -c '
import json, os
print(json.dumps({"workspace": {
    "name": os.environ["WS_NAME"],
    "description": os.environ["WS_DESC"],
    "icon": "",
    "selfLearningLoopNote": "",
    "workingDirectory": os.environ["WORKDIR"],
    "allowAllCommands": True,
}}))')

resp=$(curl -sS -b "$JAR" -X POST -H 'Content-Type: application/json' \
  -d "$body" -w '\n%{http_code}' "$BASE/workspaces")
code=$(printf '%s' "$resp" | tail -1)
json=$(printf '%s' "$resp" | sed '$d')
[ "$code" = "201" ] || { echo "create failed with HTTP $code: $json" >&2; exit 1; }

WS_ID=$(printf '%s' "$json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["workspace"]["id"])')
emit_token "$WS_ID"
REMOTE_SCRIPT
)

if [ "$LIST" = 1 ]; then
  info "Listing workspaces on $SSH_ALIAS"
  # TODO(AE-396): document command expansion.
  # shellcheck disable=SC2029
  ssh "$SSH_ALIAS" "LIST=1 TOKEN_FOR='' PORT='$AGENTRQ_PORT' WS_NAME='' WS_DESC='' WORKDIR='' bash -s" <<<"$REMOTE"
  exit 0
fi

if [ -n "$TOKEN_FOR" ]; then
  info "Fetching a fresh token for workspace $TOKEN_FOR"
  # TODO(AE-396): document command expansion.
  # shellcheck disable=SC2029
  ssh "$SSH_ALIAS" "LIST=0 TOKEN_FOR='$TOKEN_FOR' PORT='$AGENTRQ_PORT' WS_NAME='' WS_DESC='' WORKDIR='' bash -s" <<<"$REMOTE"
  exit 0
fi

info "Creating workspace '$WS_NAME' on $SSH_ALIAS"
# TODO(AE-396): document command expansion.
# shellcheck disable=SC2029
OUT="$(ssh "$SSH_ALIAS" "LIST=0 TOKEN_FOR='' PORT='$AGENTRQ_PORT' WS_NAME='$WS_NAME' WS_DESC='$WS_DESC' WORKDIR='/srv/crux-run' bash -s" <<<"$REMOTE")"

# Progress messages go to stderr and never include the token; the JSON on
# stdout is meant to be piped into a file, not read aloud.
ok "Created workspace $(printf '%s' "$OUT" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')"
printf '%s\n' "$OUT"
