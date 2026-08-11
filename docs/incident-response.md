# Incident response

## Приоритеты

1. Не уничтожить evidence.
2. Остановить дальнейший доступ/утечку.
3. Определить affected actors/data/time window.
4. Восстановить из проверенного состояния.

## Немедленные действия OWNER

- Включить emergency lock из Security Center или owner MCP tool. Это отзывает sessions, OAuth grants и object grants.
- При возможной сетевой компрометации убрать VM из LAN/Tailscale, сохранив console access.
- Зафиксировать UTC-время, симптомы, container/image IDs, `docker compose ps`, Caddy/Docker logs и read-only copy audit/backup status. Не копировать secrets в ticket/chat.
- Не редактировать audit events и не запускать destructive cleanup.

## Сценарии

- Украденный account/token: revoke user/OAuth family, завершить sessions, сменить password/TOTP recovery, проверить audit по actor/IP/correlation ID.
- Подозрение на salary leakage: lock, проверить только redacted audit/tool names; не воспроизводить запрос на real data; ротация source/finance credentials при подтверждении.
- Audit-chain failure: VM offline, forensic disk snapshot, сравнить последний restic checkpoint, восстановить в `fbm_restore_*`.
- Malware file: оставить quarantine, revoke uploader, экспортировать hash/metadata без contents, обновить signatures.
- Ransomware/host loss: не подключать backup к заражённому host; новая VM и isolated restore.

## Возврат в работу

Новая/очищенная VM, patched images, rotated affected secrets, passed restore verification и 25 mandatory security tests. Emergency lock снимает OWNER отдельным подтверждённым действием. После инцидента документируются root cause, affected data, timeline, corrective tests и срок уведомления затронутых лиц по применимым требованиям.
