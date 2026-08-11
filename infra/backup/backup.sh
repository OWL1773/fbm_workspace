#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd -P)"
BACKUP_STAGE_PARENT=""

cleanup_stage() {
  if [[ -n "$BACKUP_STAGE_PARENT" && "$BACKUP_STAGE_PARENT" == /tmp/fbm-backup.* ]]; then
    rm -rf -- "$BACKUP_STAGE_PARENT"
  fi
}
trap cleanup_stage EXIT

fail() {
  printf '%s\n' "backup failed" >&2
  exit 1
}

sha256_file() {
  sha256sum "$1"
}

finalize_bundle() {
  local bundle="$1"
  [[ -d "$bundle/postgres" && -d "$bundle/minio" ]] || fail
  [[ -f "$bundle/audit-checkpoint.json" && -f "$bundle/config-inventory.json" ]] || fail

  local dump_count object_count created_at
  dump_count="$(find "$bundle/postgres" -type f -name '*.dump' | wc -l | tr -d ' ')"
  object_count="$(find "$bundle/minio" -type f | wc -l | tr -d ' ')"
  created_at="$(date -u +'%Y-%m-%dT%H:%M:%SZ')"
  jq -n \
    --arg created_at "$created_at" \
    --argjson postgres_dumps "$dump_count" \
    --argjson object_count "$object_count" \
    '{format_version: 1, created_at: $created_at, postgres_dumps: $postgres_dumps, object_count: $object_count}' \
    >"$bundle/.manifest.json.tmp"
  mv -- "$bundle/.manifest.json.tmp" "$bundle/manifest.json"

  (
    cd -- "$bundle"
    find . -type f ! -name 'checksums.sha256' ! -name '.checksums.sha256.tmp' -print |
      LC_ALL=C sort |
      while IFS= read -r item; do
        sha256_file "$item"
      done
  ) >"$bundle/.checksums.sha256.tmp"
  mv -- "$bundle/.checksums.sha256.tmp" "$bundle/checksums.sha256"
}

run_test_mode() {
  local source="$1" output="$2"
  [[ "${FBM_BACKUP_TEST_MODE:-}" == "1" ]] || fail
  [[ -d "$source" && ! -e "$output" ]] || fail
  case "$output" in
    /|"${HOME:-/nonexistent}"|"") fail ;;
  esac
  mkdir -p -- "$output"
  cp -R -- "$source/." "$output/"
  finalize_bundle "$output"
  printf '%s\n' "backup bundle created"
}

run_inside() {
  : "${BACKUP_DATABASE_HOST:=postgres}"
  : "${BACKUP_DATABASE_PORT:=5432}"
  : "${BACKUP_DATABASE_NAME:=fbm}"
  : "${BACKUP_DATABASE_USER:=fbm_backup}"
  : "${BACKUP_DB_PASSWORD_FILE:=/run/secrets/backup_db_password}"
  : "${MINIO_ENDPOINT:=http://minio:9000}"
  : "${MINIO_BACKUP_ACCESS_KEY:?MINIO_BACKUP_ACCESS_KEY is required}"
  : "${MINIO_BACKUP_SECRET_KEY:?MINIO_BACKUP_SECRET_KEY is required}"
  : "${RESTIC_REPOSITORY:?RESTIC_REPOSITORY is required}"
  : "${RESTIC_PASSWORD_FILE:=/run/secrets/restic_password}"
  [[ -r "$BACKUP_DB_PASSWORD_FILE" && -r "$RESTIC_PASSWORD_FILE" ]] || fail

  local stage_parent bundle_name bundle pgpass snapshot_id backup_id
  stage_parent="$(mktemp -d /tmp/fbm-backup.XXXXXXXX)"
  [[ "$stage_parent" == /tmp/fbm-backup.* ]] || fail
  BACKUP_STAGE_PARENT="$stage_parent"
  backup_id="$(date -u +'%Y%m%dT%H%M%SZ')"
  bundle_name="fbm-backup-$backup_id"
  bundle="$stage_parent/$bundle_name"
  mkdir -p -- "$bundle/postgres" "$bundle/minio/fbm-attachments" "$bundle/minio/fbm-exports"

  pgpass="$stage_parent/pgpass"
  printf '%s:%s:%s:%s:%s\n' \
    "$BACKUP_DATABASE_HOST" "$BACKUP_DATABASE_PORT" "$BACKUP_DATABASE_NAME" \
    "$BACKUP_DATABASE_USER" "$(<"$BACKUP_DB_PASSWORD_FILE")" >"$pgpass"
  chmod 600 "$pgpass"
  export PGPASSFILE="$pgpass"

  pg_dump \
    --host "$BACKUP_DATABASE_HOST" \
    --port "$BACKUP_DATABASE_PORT" \
    --username "$BACKUP_DATABASE_USER" \
    --dbname "$BACKUP_DATABASE_NAME" \
    --format custom \
    --compress 6 \
    --file "$bundle/postgres/fbm.dump"

  psql \
    --host "$BACKUP_DATABASE_HOST" \
    --port "$BACKUP_DATABASE_PORT" \
    --username "$BACKUP_DATABASE_USER" \
    --dbname "$BACKUP_DATABASE_NAME" \
    --no-psqlrc --tuples-only --no-align \
    --command "SELECT coalesce((SELECT json_build_object('sequence_no', sequence_no, 'event_hash', event_hash) FROM audit.event ORDER BY sequence_no DESC LIMIT 1), json_build_object('sequence_no', 0, 'event_hash', NULL))" \
    >"$bundle/audit-checkpoint.json"

  export MC_CONFIG_DIR="$stage_parent/.mc"
  mc alias set fbm "$MINIO_ENDPOINT" "$MINIO_BACKUP_ACCESS_KEY" "$MINIO_BACKUP_SECRET_KEY" \
    >/dev/null
  mc mirror --overwrite fbm/fbm-attachments "$bundle/minio/fbm-attachments" >/dev/null
  mc mirror --overwrite fbm/fbm-exports "$bundle/minio/fbm-exports" >/dev/null

  jq -n \
    --arg image_tag "${FBM_IMAGE_TAG:-unknown}" \
    --arg database "$BACKUP_DATABASE_NAME" \
    --arg pg_dump_version "$(pg_dump --version)" \
    --arg restic_version "$(restic version | head -1)" \
    '{image_tag: $image_tag, database: $database, tools: {pg_dump: $pg_dump_version, restic: $restic_version}, services: ["postgres", "minio"]}' \
    >"$bundle/config-inventory.json"

  finalize_bundle "$bundle"
  if ! restic snapshots --json >/dev/null 2>&1; then
    restic init >/dev/null
  fi
  snapshot_id="$(
    cd -- "$stage_parent"
    restic backup "$bundle_name" --tag fbm --tag "$backup_id" --json |
      jq -er 'select(.message_type == "summary") | .snapshot_id'
  )"
  [[ "$snapshot_id" =~ ^[0-9a-f]{8,64}$ ]] || fail

  if [[ -n "${BACKUP_STATUS_DIR:-}" ]]; then
    mkdir -p -- "$BACKUP_STATUS_DIR"
    jq -n --arg backup_id "$backup_id" --arg snapshot_id "$snapshot_id" \
      --arg completed_at "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" \
      '{backup_id: $backup_id, snapshot_id: $snapshot_id, completed_at: $completed_at, verified: false}' \
      >"$BACKUP_STATUS_DIR/.last-success.json.tmp"
    mv -- "$BACKUP_STATUS_DIR/.last-success.json.tmp" "$BACKUP_STATUS_DIR/last-success.json"
  fi
  printf '%s\n' "backup completed: $snapshot_id"
}

env_file=""
test_source=""
test_output=""
inside=0
while (($#)); do
  case "$1" in
    --env-file) env_file="${2:-}"; shift 2 ;;
    --inside) inside=1; shift ;;
    --test-source) test_source="${2:-}"; shift 2 ;;
    --test-output) test_output="${2:-}"; shift 2 ;;
    *) fail ;;
  esac
done

if [[ -n "$test_source" || -n "$test_output" ]]; then
  run_test_mode "$test_source" "$test_output"
elif ((inside)); then
  run_inside
else
  [[ -f "$env_file" ]] || fail
  exec docker compose --env-file "$env_file" -f "$PROJECT_ROOT/compose.yaml" \
    run --rm --build --user "$(id -u):$(id -g)" backup /opt/fbm/backup.sh --inside
fi
