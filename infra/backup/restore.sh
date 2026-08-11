#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd -P)"

fail() {
  printf '%s\n' "restore requires an isolated target named fbm_restore_<name>" >&2
  exit 1
}

env_file="${FBM_ENV_FILE:-/etc/fbm/production.env}"
target_project=""
backup_id=""
while (($#)); do
  case "$1" in
    --env-file) env_file="${2:-}"; shift 2 ;;
    --target-compose-project) target_project="${2:-}"; shift 2 ;;
    --backup-id) backup_id="${2:-}"; shift 2 ;;
    *) fail ;;
  esac
done

[[ "$target_project" =~ ^fbm_restore_[a-z0-9][a-z0-9_-]{0,40}$ ]] || fail
[[ -f "$env_file" && "$backup_id" =~ ^(latest|[0-9a-f]{8,64})$ ]] || fail
command -v docker >/dev/null || fail

state_root="${FBM_RESTORE_STATE_ROOT:-/var/lib/fbm/restore-tests}"
target_dir="$state_root/$target_project"
[[ "$target_dir" == "$state_root"/fbm_restore_* && ! -e "$target_dir" ]] || fail
mkdir -p -- "$target_dir"
chmod 700 "$target_dir"

compose=(docker compose --env-file "$env_file" -f "$PROJECT_ROOT/compose.yaml" -p "$target_project")
"${compose[@]}" run --rm --no-deps --user "$(id -u):$(id -g)" \
  -v "$target_dir:/restore" backup \
  restic restore "$backup_id" --target /restore >/dev/null
manifest="$(find "$target_dir" -type f -name manifest.json -print -quit)"
[[ -n "$manifest" ]] || fail
bundle="$(dirname -- "$manifest")"
[[ -n "$bundle" && "$bundle" == "$target_dir"/* ]] || fail

"$SCRIPT_DIR/verify-restore.sh" --bundle-dir "$bundle"
"${compose[@]}" up -d postgres minio minio-init >/dev/null
"${compose[@]}" exec -T postgres sh -eu -c \
  'pg_restore --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --clean --if-exists' \
  <"$bundle/postgres/fbm.dump"

"${compose[@]}" run --rm --no-deps \
  -v "$bundle/minio:/restore/minio:ro" \
  --entrypoint /bin/sh minio-init -eu -c '
    mc alias set restore http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null
    mc mirror --overwrite /restore/minio/fbm-attachments restore/fbm-attachments >/dev/null
    mc mirror --overwrite /restore/minio/fbm-exports restore/fbm-exports >/dev/null
  '

jq -n --arg project "$target_project" --arg bundle "$bundle" --arg backup_id "$backup_id" \
  '{project: $project, bundle: $bundle, backup_id: $backup_id}' >"$target_dir/restore-state.json"
printf '%s\n' "restore completed in isolated project: $target_project"
