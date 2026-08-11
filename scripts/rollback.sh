#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"

fail() {
  printf '%s\n' 'rollback failed; database migrations were not reversed' >&2
  exit 1
}

env_file=""
while (($#)); do
  case "$1" in
    --env-file) env_file="${2:-}"; shift 2 ;;
    *) fail ;;
  esac
done
[[ -f "$env_file" ]] || fail

state_dir="${FBM_STATE_DIR:-/var/lib/fbm/releases}"
state_file="$state_dir/state.json"
[[ -r "$state_file" ]] || fail
current_tag="$(jq -er '.current' "$state_file")"
previous_tag="$(jq -er '.previous' "$state_file")"
[[ "$previous_tag" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]] || fail

for image in workspace-web finance-engine mcp-gateway export-worker; do
  docker image inspect "fbm/$image:$previous_tag" >/dev/null || fail
done
"$PROJECT_ROOT/infra/backup/backup.sh" --env-file "$env_file"
compose=(docker compose --env-file "$env_file" -f "$PROJECT_ROOT/compose.yaml")
FBM_IMAGE_TAG="$previous_tag" "${compose[@]}" up -d --no-build --wait --wait-timeout 180 \
  --remove-orphans
FBM_IMAGE_TAG="$previous_tag" "${compose[@]}" exec -T workspace-web \
  python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=5)"

jq -n --arg current "$previous_tag" --arg previous "$current_tag" \
  --arg updated_at "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" \
  '{current: $current, previous: $previous, updated_at: $updated_at}' >"$state_dir/.state.json.tmp"
mv -- "$state_dir/.state.json.tmp" "$state_file"
printf '%s\n' "release rolled back to: $previous_tag"
