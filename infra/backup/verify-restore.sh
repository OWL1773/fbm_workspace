#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd -P)"

integrity_fail() {
  printf '%s\n' "integrity verification failed" >&2
  exit 1
}

verify_bundle() {
  local bundle="$1"
  [[ -d "$bundle" && -f "$bundle/manifest.json" && -f "$bundle/checksums.sha256" ]] ||
    integrity_fail
  (
    cd -- "$bundle"
    sha256sum --check --strict checksums.sha256 >/dev/null
  ) || integrity_fail
  jq -e '
    .format_version == 1 and
    (.postgres_dumps | type == "number" and . >= 1) and
    (.object_count | type == "number" and . >= 0)
  ' "$bundle/manifest.json" >/dev/null || integrity_fail
  jq -e '
    (.sequence_no | type == "number" and . >= 0) and
    (.event_hash == null or (.event_hash | test("^[0-9a-f]{64}$")))
  ' "$bundle/audit-checkpoint.json" >/dev/null || integrity_fail
  printf '%s\n' "backup bundle integrity verified"
}

bundle_dir=""
env_file="${FBM_ENV_FILE:-/etc/fbm/production.env}"
target_project=""
while (($#)); do
  case "$1" in
    --bundle-dir) bundle_dir="${2:-}"; shift 2 ;;
    --env-file) env_file="${2:-}"; shift 2 ;;
    --target-compose-project) target_project="${2:-}"; shift 2 ;;
    *) integrity_fail ;;
  esac
done

if [[ -n "$bundle_dir" ]]; then
  verify_bundle "$bundle_dir"
  exit 0
fi

[[ "$target_project" =~ ^fbm_restore_[a-z0-9][a-z0-9_-]{0,40}$ && -f "$env_file" ]] ||
  integrity_fail
state_root="${FBM_RESTORE_STATE_ROOT:-/var/lib/fbm/restore-tests}"
state_file="$state_root/$target_project/restore-state.json"
[[ -f "$state_file" ]] || integrity_fail
bundle_dir="$(jq -er '.bundle' "$state_file")"
[[ "$bundle_dir" == "$state_root/$target_project"/* ]] || integrity_fail
verify_bundle "$bundle_dir"

checkpoint_sequence="$(jq -er '.sequence_no' "$bundle_dir/audit-checkpoint.json")"
checkpoint_hash="$(jq -r '.event_hash // ""' "$bundle_dir/audit-checkpoint.json")"
compose=(docker compose --env-file "$env_file" -f "$PROJECT_ROOT/compose.yaml" -p "$target_project")
database_verified="$(
  "${compose[@]}" exec -T postgres sh -eu -c '
    exec psql --no-psqlrc --set ON_ERROR_STOP=1 \
      --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
      --set expected_sequence="$1" --set expected_hash="$2" \
      --tuples-only --no-align
  ' verify "$checkpoint_sequence" "$checkpoint_hash" <<'SQL'
WITH links AS (
    SELECT count(*) AS broken
    FROM (
        SELECT previous_event_hash, lag(event_hash) OVER (ORDER BY sequence_no) AS expected_previous
        FROM audit.event
    ) chain
    WHERE previous_event_hash IS DISTINCT FROM expected_previous
), hashes AS (
    SELECT count(*) AS broken
    FROM audit.event
    WHERE event_hash <> encode(
        public.digest(
            convert_to(
                coalesce(previous_event_hash, '') || id::text ||
                to_char(timestamp AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') ||
                payload::text,
                'UTF8'
            ),
            'sha256'
        ),
        'hex'
    )
), latest AS (
    SELECT coalesce(max(sequence_no), 0) AS sequence_no,
           (array_agg(event_hash ORDER BY sequence_no DESC))[1] AS event_hash
    FROM audit.event
)
SELECT links.broken = 0
   AND hashes.broken = 0
   AND latest.sequence_no >= :'expected_sequence'::bigint
   AND (
       :'expected_hash' = '' OR
       latest.sequence_no <> :'expected_sequence'::bigint OR
       latest.event_hash = :'expected_hash'
   )
   AND NOT has_schema_privilege('fbm_workspace', 'finance', 'USAGE')
   AND NOT has_schema_privilege('fbm_finance', 'workspace', 'USAGE')
   AND NOT has_table_privilege('fbm_audit_writer', 'audit.event', 'UPDATE')
FROM links, hashes, latest;
SQL
)"
[[ "$(printf '%s' "$database_verified" | tr -d '[:space:]')" == "t" ]] || integrity_fail

expected_objects="$(jq -er '.object_count' "$bundle_dir/manifest.json")"
actual_objects="$(
  "${compose[@]}" run --rm --no-deps --entrypoint /bin/sh minio-init -eu -c '
    mc alias set verify http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null
    { mc find verify/fbm-attachments; mc find verify/fbm-exports; } | wc -l
  ' | tr -d ' '
)"
[[ "$actual_objects" == "$expected_objects" ]] || integrity_fail
printf '%s\n' "isolated restore verified"
