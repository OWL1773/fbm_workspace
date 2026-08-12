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
- INTERNAL-документы базы знаний хранятся как private CLEAN attachments; MCP возвращает только current/unrestricted фрагменты до 1 200 символов с заголовком и диапазоном строк.
- Team finance summary считается RESTRICTED-derived, но выдаётся как отдельный безопасный DTO: диапазон, валюта, месяц и версия policy.
- Superset credentials относятся к RESTRICTED и хранятся только в mounted `0600` files. В каталог попадают hostname и allowlisted dataset ids, но не логины, пароли или access tokens.
- Агрегированные social/API metrics относятся к INTERNAL. Пользовательские идентификаторы, email, auth tables, персональные платежи, возвраты и выручка по пользователю не входят в общий аналитический каталог.
- Метрика `active_youtube_channels` использует принудительное скользящее окно: текущая UTC-дата и 29 предыдущих календарных дней. Пользователь не может снять этот фильтр.
- Export manifest фиксирует dataset/query/classification/actor/checksum; скачивание одноразовое и повторно авторизуется.

## Запрещено

Копировать production dumps в репозиторий/devcontainer, включать salaries/rates/BI credentials в логи и exceptions, использовать реальные данные в тестах, открывать MinIO anonymous access, добавлять generic SQL/filesystem/Superset SQL MCP tool.
