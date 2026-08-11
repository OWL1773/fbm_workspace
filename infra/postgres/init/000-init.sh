#!/bin/sh
set -eu

: "${MIGRATOR_DB_PASSWORD:?MIGRATOR_DB_PASSWORD is required}"
: "${WORKSPACE_DB_PASSWORD:?WORKSPACE_DB_PASSWORD is required}"
: "${FINANCE_DB_PASSWORD:?FINANCE_DB_PASSWORD is required}"
: "${AUDIT_WRITER_DB_PASSWORD:?AUDIT_WRITER_DB_PASSWORD is required}"
: "${AUDIT_READER_DB_PASSWORD:?AUDIT_READER_DB_PASSWORD is required}"
: "${READONLY_ADAPTER_DB_PASSWORD:?READONLY_ADAPTER_DB_PASSWORD is required}"
: "${BACKUP_DB_PASSWORD_FILE:=/run/secrets/backup_db_password}"
[ -r "$BACKUP_DB_PASSWORD_FILE" ] || {
  printf '%s\n' 'backup database password is unavailable' >&2
  exit 1
}
BACKUP_DB_PASSWORD="$(cat "$BACKUP_DB_PASSWORD_FILE")"
export BACKUP_DB_PASSWORD

psql --set ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv migrator_password MIGRATOR_DB_PASSWORD
\getenv workspace_password WORKSPACE_DB_PASSWORD
\getenv finance_password FINANCE_DB_PASSWORD
\getenv audit_writer_password AUDIT_WRITER_DB_PASSWORD
\getenv audit_reader_password AUDIT_READER_DB_PASSWORD
\getenv readonly_adapter_password READONLY_ADAPTER_DB_PASSWORD
\getenv backup_password BACKUP_DB_PASSWORD
\i /opt/fbm/sql/001-create-roles.sql
\i /opt/fbm/sql/002-create-schemas.sql
\i /opt/fbm/sql/003-audit-append.sql
\i /opt/fbm/sql/004-verify-privileges.sql
\i /opt/fbm/sql/005-finance-engine.sql
SQL
