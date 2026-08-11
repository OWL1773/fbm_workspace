#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd -P)"

fail() {
  printf '%s\n' "retention failed" >&2
  exit 1
}

env_file=""
inside=0
while (($#)); do
  case "$1" in
    --env-file) env_file="${2:-}"; shift 2 ;;
    --inside) inside=1; shift ;;
    *) fail ;;
  esac
done

if ((inside)); then
  : "${RESTIC_REPOSITORY:?RESTIC_REPOSITORY is required}"
  : "${RESTIC_PASSWORD_FILE:=/run/secrets/restic_password}"
  [[ -r "$RESTIC_PASSWORD_FILE" ]] || fail
  restic forget \
    --tag fbm \
    --keep-daily 7 \
    --keep-weekly 5 \
    --keep-monthly 12 \
    --keep-yearly 7 \
    --prune
  printf '%s\n' "retention completed"
else
  [[ -f "$env_file" ]] || fail
  exec docker compose --env-file "$env_file" -f "$PROJECT_ROOT/compose.yaml" \
    run --rm --user "$(id -u):$(id -g)" backup /opt/fbm/retention.sh --inside
fi
