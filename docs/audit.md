# Audit и Security Center

Audit записывается в схему `audit` через `SECURITY DEFINER` функцию `audit.append_event(jsonb)`. Роль `fbm_audit_writer` может только вызвать функцию; прямые INSERT/UPDATE/DELETE запрещены. Trigger блокирует изменение уже созданного события. `fbm_audit_reader` имеет только SELECT.

## Событие

Payload содержит actor UUID/channel, action, resource type/id, status, timestamp/correlation ID и redacted metadata. Пароли, tokens, TOTP, salaries/rates, keys и file contents отсутствуют. Каждая строка содержит previous hash и SHA-256 текущего canonical payload, образуя проверяемую цепочку.

Security Center доступен OWNER и AUDITOR только для чтения. Он показывает проверку цепочки, события, security alerts, emergency lock, состояние БД/диска и свежесть backup. Public `/healthz` намеренно не раскрывает компоненты.

## Проверки

- Приложение: `verify_audit_chain()` в Security Center.
- Backup: последний `sequence_no/event_hash` включён в `audit-checkpoint.json` и checksums.
- Restore drill: `verify-restore.sh` пересчитывает links/hashes и сверяет checkpoint.

При нарушении цепочки не исправлять таблицу вручную. Активировать emergency lock, сохранить логи/диски, отделить VM от сети и следовать [incident response](incident-response.md).
