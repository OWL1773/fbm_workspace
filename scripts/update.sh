#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"

fail() {
  printf '%s\n' 'update failed; existing release was not declared healthy' >&2
  exit 1
}

env_file=""
image_tag=""
while (($#)); do
  case "$1" in
    --env-file) env_file="${2:-}"; shift 2 ;;
    --image-tag) image_tag="${2:-}"; shift 2 ;;
    *) fail ;;
  esac
done
[[ -f "$env_file" && "$image_tag" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]] || fail

state_dir="${FBM_STATE_DIR:-/var/lib/fbm/releases}"
mkdir -p -- "$state_dir"
[[ -w "$state_dir" ]] || fail
state_file="$state_dir/state.json"
previous_tag="$(jq -r '.current // empty' "$state_file" 2>/dev/null || true)"
if [[ -z "$previous_tag" ]]; then
  previous_tag="$(sed -n 's/^FBM_IMAGE_TAG=//p' "$env_file" | tail -1)"
fi
[[ -z "$previous_tag" || "$previous_tag" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]] || fail
[[ -z "$previous_tag" || "$image_tag" != "$previous_tag" ]] || fail

"$SCRIPT_DIR/check-secrets.sh"
"$PROJECT_ROOT/infra/backup/backup.sh" --env-file "$env_file"

compose=(docker compose --env-file "$env_file" -f "$PROJECT_ROOT/compose.yaml")
FBM_IMAGE_TAG="$image_tag" "${compose[@]}" build workspace-web finance-engine mcp-gateway export-worker backup
FBM_IMAGE_TAG="$image_tag" "${compose[@]}" run --rm migrate
FBM_IMAGE_TAG="$image_tag" "${compose[@]}" up -d --wait --wait-timeout 180 --remove-orphans
FBM_IMAGE_TAG="$image_tag" "${compose[@]}" exec -T workspace-web \
  python -c "import os, urllib.request; host=os.environ['FBM_ALLOWED_HOSTS'].split(',', 1)[0]; request=urllib.request.Request('http://127.0.0.1:8000/healthz', headers={'Host': host, 'X-Forwarded-Proto': 'https'}); urllib.request.urlopen(request, timeout=5)"

jq -n --arg current "$image_tag" --arg previous "$previous_tag" \
  --arg updated_at "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" \
  '{current: $current, previous: $previous, updated_at: $updated_at}' >"$state_dir/.state.json.tmp"
mv -- "$state_dir/.state.json.tmp" "$state_file"
printf '%s\n' "release active: $image_tag"
