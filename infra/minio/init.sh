#!/bin/sh
set -eu

mc alias set fbm http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD"
mc mb --ignore-existing fbm/fbm-attachments fbm/fbm-exports
mc anonymous set none fbm/fbm-attachments
mc anonymous set none fbm/fbm-exports

mc admin policy create fbm fbm-workspace-attachments /policies/workspace-attachments.json
mc admin policy create fbm fbm-export-artifacts /policies/export-artifacts.json
mc admin policy create fbm fbm-export-downloads /policies/export-downloads.json
mc admin policy create fbm fbm-backup-reader /policies/backup-reader.json

mc admin user add fbm "$MINIO_WORKSPACE_ACCESS_KEY" "$MINIO_WORKSPACE_SECRET_KEY" || \
  mc admin user enable fbm "$MINIO_WORKSPACE_ACCESS_KEY"
mc admin user add fbm "$MINIO_EXPORT_ACCESS_KEY" "$MINIO_EXPORT_SECRET_KEY" || \
  mc admin user enable fbm "$MINIO_EXPORT_ACCESS_KEY"
mc admin user add fbm "$MINIO_DOWNLOAD_ACCESS_KEY" "$MINIO_DOWNLOAD_SECRET_KEY" || \
  mc admin user enable fbm "$MINIO_DOWNLOAD_ACCESS_KEY"
mc admin user add fbm "$MINIO_BACKUP_ACCESS_KEY" "$MINIO_BACKUP_SECRET_KEY" || \
  mc admin user enable fbm "$MINIO_BACKUP_ACCESS_KEY"

mc admin policy attach fbm fbm-workspace-attachments --user "$MINIO_WORKSPACE_ACCESS_KEY"
mc admin policy attach fbm fbm-export-artifacts --user "$MINIO_EXPORT_ACCESS_KEY"
mc admin policy attach fbm fbm-export-downloads --user "$MINIO_DOWNLOAD_ACCESS_KEY"
mc admin policy attach fbm fbm-backup-reader --user "$MINIO_BACKUP_ACCESS_KEY"
