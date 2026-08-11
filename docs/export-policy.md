# Политика выгрузок

## Жизненный цикл

Малый INTERNAL export сразу получает `APPROVED`; чувствительный начинает с `PENDING_APPROVAL`. Далее: `APPROVED → PROCESSING → READY → EXPIRED/FAILED`, либо `DENIED/CANCELLED`. Query и classification фиксируются в immutable request. Для чувствительного dataset требуется отдельный approver; self-approval и stale version отклоняются транзакционно.

## Worker

Worker не принимает решение о доступе. Он читает только утверждённый job, повторяет field policy, нейтрализует CSV/XLSX formulas (`=`, `+`, `-`, `@`), ограничивает строки/байты, формирует manifest и SHA-256, затем пишет в private `fbm-exports` отдельным MinIO identity.

## Скачивание

MCP возвращает только статус, но не bytes и не presigned URL. Web повторно проверяет active actor, object/dataset grant, classification и expiry, после чего выдаёт opaque one-time token. Token хранится хешированным, имеет короткий TTL, атомарно помечается использованным до передачи объекта и не переиспользуется.

## Запреты

- Нет raw SQL/export tool.
- Нет anonymous bucket и постоянных публичных ссылок.
- Нет salary/rate export через общий workflow.
- Нет approval после изменения версии request.
- Нет логирования download token, содержимого или source credentials.

Каждый request, approval, generation, grant, download, denial и expiry имеет correlation ID и audit event.
