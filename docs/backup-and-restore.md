# Backup и восстановление

## Состав и шифрование

Backup job создаёт PostgreSQL 18 custom dump с owners/ACL, зеркала private buckets `fbm-attachments` и `fbm-exports`, последний audit checkpoint, sanitized inventory, manifest и SHA-256 checksums. Bundle отправляется в restic repository, зашифрованный независимым password. DB/MinIO identities read-only; root credentials отсутствуют.

GFS retention: 7 daily, 5 weekly, 12 monthly, 7 yearly. Repository должен находиться на физически отдельном зашифрованном носителе.

## Расписание

Ежедневно после закрытия рабочих операций:

```bash
sudo -u fbm /opt/fbm/app/infra/backup/backup.sh --env-file /etc/fbm/production.env
sudo -u fbm /opt/fbm/app/infra/backup/retention.sh --env-file /etc/fbm/production.env
```

Успех фиксируется атомарно в `/var/lib/fbm/backup-status/last-success.json` без secret values. Настроить systemd timer и alert, если файл старше 26 часов. Не направлять `set -x`/environment в логи.

## Restore drill

Никогда не восстанавливать поверх production. Скрипт принимает только project name `fbm_restore_*`, создающий отдельные volumes/networks.

```bash
export FBM_RESTORE_STATE_ROOT=/var/lib/fbm/restore-tests
sudo -u fbm /opt/fbm/app/infra/backup/restore.sh \
  --env-file /etc/fbm/production.env \
  --target-compose-project fbm_restore_monthly \
  --backup-id latest
sudo -u fbm /opt/fbm/app/infra/backup/verify-restore.sh \
  --env-file /etc/fbm/production.env \
  --target-compose-project fbm_restore_monthly
```

Verification проверяет bundle checksums, audit links/hashes/checkpoint, PostgreSQL privilege boundaries и количество MinIO objects. После фиксации отчёта:

```bash
docker compose --env-file /etc/fbm/production.env -f /opt/fbm/app/compose.yaml \
  -p fbm_restore_monthly down -v
```

Каталог restore state удалить только после проверки, следуя точному пути `/var/lib/fbm/restore-tests/fbm_restore_monthly`.

## Disaster recovery

Поднять новую чистую VM той же или более новой patch-версии PostgreSQL 18, установить checkout нужного immutable tag, восстановить только в isolated project, проверить, затем переключить private DNS. Смена credentials и OAuth revoke обязательны, если причиной была компрометация. RPO — 24 часа, целевой RTO для трёхпользовательского MVP — 4 часа после доступности backup и host.
