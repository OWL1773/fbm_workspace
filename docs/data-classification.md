# Классификация данных

| Класс | Примеры | Preview | MCP | Export | Retention |
|---|---|---|---|---|---|
| INTERNAL | задачи, статусы, публичные внутри команды метрики | по object grant | разрешённые поля | обычно без approval | по сроку проекта |
| CONFIDENTIAL | клиентские документы, детальные операционные строки | mask + малый limit | только allowlisted поля | policy/возможный approval | по договору |
| RESTRICTED | зарплаты, ставки, finance private result, credentials, TOTP | запрещён обычным UI | запрещён физически | только специальный owner flow; finance raw export не реализован | минимально необходимый срок |

## Правила обработки

- Классификация хранится у dataset/file и усиливает, но не расширяет RBAC.
- Скрытые поля удаляются до сериализации. Нельзя фильтровать по полю, которое actor не может фильтровать.
- Preview и query имеют allowlist metrics/dimensions/operators, limit строк, байт и времени.
- Вложения сначала попадают в quarantine, проходят MIME/extension/size/zip checks и ClamAV; до статуса CLEAN скачивание запрещено.
- Shared Codex project не содержит raw documents, credentials или production `.env`. Codex получает лишь результат разрешённого MCP tool.
- Team finance summary считается RESTRICTED-derived, но выдаётся как отдельный безопасный DTO: диапазон, валюта, месяц и версия policy.
- Export manifest фиксирует dataset/query/classification/actor/checksum; скачивание одноразовое и повторно авторизуется.

## Запрещено

Копировать production dumps в репозиторий/devcontainer, включать salaries/rates в логи и exceptions, использовать реальные данные в тестах, открывать MinIO anonymous access, добавлять generic SQL/filesystem MCP tool.
