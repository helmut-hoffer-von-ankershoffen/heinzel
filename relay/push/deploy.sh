#!/usr/bin/env bash
# Deploy the push relay Worker (ADR 0176) and set its three APNs secrets from the owner's local key directory.
# Values never reach the terminal, the process list or a file: each is piped from the file into `wrangler secret put`
# by shell builtins only. Needs `npx wrangler login` once (the owner's Cloudflare sign-in).
#
#   ./deploy.sh            deploy, then set the secrets
#   ./deploy.sh deploy     only deploy (the relay answers 502 to pushes until the secrets are set)
#   ./deploy.sh secrets    only set the secrets
#
# APNS_DIR (default ~/.appstoreconnect/apns) holds apns.env (APNS_KEY_ID, APNS_TEAM_ID, APNS_TOPIC, optional
# APNS_KEY_PATH) and the .p8 key, by default AuthKey_<APNS_KEY_ID>.p8.
set -euo pipefail
set +x
cd "$(dirname "$0")"
APNS_DIR="${APNS_DIR:-$HOME/.appstoreconnect/apns}"
read -ra WRANGLER <<<"${WRANGLER_CMD:-npx --yes wrangler@4}" # replaced only by the tests

value() { # the value of NAME in apns.env, unquoted, without printing it
  local line
  while IFS= read -r line || [[ -n $line ]]; do
    [[ $line =~ ^[[:space:]]*(export[[:space:]]+)?$1= ]] || continue
    line="${line#*=}"
    line="${line%\"}"; line="${line#\"}"; line="${line%\'}"; line="${line#\'}"
    REPLY="$line"
    return 0
  done <"$APNS_DIR/apns.env"
  REPLY=""
}

secrets() {
  [[ -r $APNS_DIR/apns.env ]] || { echo "missing $APNS_DIR/apns.env" >&2; exit 1; }
  value APNS_KEY_ID; local key_id="$REPLY"
  value APNS_TEAM_ID; local team_id="$REPLY"
  value APNS_TOPIC; local topic="$REPLY"
  value APNS_KEY_PATH; local key_path="${REPLY/#\~/$HOME}"
  [[ -n $key_path ]] || key_path="$APNS_DIR/AuthKey_$key_id.p8"
  [[ -n $key_id && -n $team_id ]] || { echo "APNS_KEY_ID or APNS_TEAM_ID missing in apns.env" >&2; exit 1; }
  [[ -r $key_path ]] || { echo "the .p8 key named by apns.env is not readable" >&2; exit 1; }
  if [[ -n $topic ]] && ! grep -q "^APNS_TOPIC = \"$topic\"$" wrangler.toml; then
    echo "apns.env's APNS_TOPIC differs from wrangler.toml's" >&2; exit 1
  fi
  printf '%s' "$key_id" | "${WRANGLER[@]}" secret put APNS_KEY_ID >/dev/null
  printf '%s' "$team_id" | "${WRANGLER[@]}" secret put APNS_TEAM_ID >/dev/null
  "${WRANGLER[@]}" secret put APNS_KEY <"$key_path" >/dev/null
  echo "set APNS_KEY_ID, APNS_TEAM_ID and APNS_KEY"
}

deploy() {
  node --test test/*.test.js >/dev/null
  "${WRANGLER[@]}" deploy
}

case "${1:-all}" in
  deploy) deploy ;;
  secrets) secrets ;;
  all) deploy && secrets ;;
  *) echo "usage: $0 [deploy|secrets]" >&2; exit 2 ;;
esac
