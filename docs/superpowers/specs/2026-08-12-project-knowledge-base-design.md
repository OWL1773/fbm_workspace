# Project Knowledge Base Design

## Goal

Добавить в FBM Workspace отдельную управляемую базу нормативных и продуктовых знаний и импортировать в неё `ru_language_gate_rules.md` версии `1.0` от `2026-07-01`. Сотрудники должны находить правила обычным вопросом в Codex и получать выдержки с точным заголовком и диапазоном строк источника.

## Chosen approach

Создать Django app `knowledge` с собственными моделями документов и поисковых фрагментов. Это сохраняет смысл документа и не смешивает его с договорами, аналитическими datasets или пользовательскими файлами. Исходный Markdown проходит существующие quarantine, MIME и ClamAV границы и хранится в private MinIO; в PostgreSQL находятся только метаданные и разрешённый поисковый текст.

Отклонённые варианты:

- импорт как `ContractDocument.Kind.OTHER` загрязняет договорный поиск и карточки контрагентов;
- сохранение только как `SpecificationVersion` не даёт MCP-поиска и цитат;
- универсальный filesystem/search MCP нарушает существующую архитектурную границу.

## Data model and versioning

`KnowledgeDocument` хранит project, private attachment, стабильный `document_key`, title, version, effective date, source SHA-256, classification, structured metadata, MCP visibility и флаг current. Версия неизменяема: повторный импорт того же SHA возвращает существующий документ, а другое содержимое под теми же key/version отклоняется. Новая версия становится current, предыдущая остаётся для аудита, но обычный поиск возвращает только current.

`KnowledgeChunk` хранит document, ordinal, полный путь Markdown-заголовков, начальную и конечную строки, текст, SHA-256 и restriction flags. Парсер делит документ по заголовкам и безопасным границам размера, сохраняя исходную нумерацию строк. Фрагменты не содержат произвольных путей файловой системы.

## Import flow

Management command принимает явный Markdown path, project code, actor email, document key, title, version и effective date. Ограничения: regular file без symlink, UTF-8, максимум 2 MiB, расширение `.md`, непустой текст и корректные параметры. Команда сначала полностью валидирует и разбивает файл, затем использует существующие `quarantine_upload` и `scan_attachment`, и публикует chunks только после статуса CLEAN.

Импорт выполняется с audit events без содержимого документа. В логи выводятся только key, version и число фрагментов. При malware rejection или ошибке публикации документ и chunks не становятся видимыми.

## Search and authorization

Новый read-only MCP tool `fbm_search_knowledge` принимает query до 500 символов, необязательный project id и limit 1–5. Django endpoint определяет личного actor, ограничивает документы через `projects_for(actor)`, требует current/MCP-visible/CLEAN и исключает restricted chunks.

PostgreSQL использует полнотекстовый поиск одновременно по русскому естественному тексту и simple technical tokens. SQLite-тесты используют ограниченный Unicode casefold fallback. Ответ содержит только document id, title, version, effective date, heading path, lines, source name и выдержку до 1 200 символов. Raw Markdown download, object key, local path и SQL через MCP не выдаются.

## Imported document policy

`ru-language-gate` относится к INTERNAL и размещается в проекте `ANALYTICS`. Его основная политика: recall-first; автомат может выставлять только `approved` или `pending_review`, а `rejected` — только админ. Админские решения имеют приоритет. Конфликтные языковые признаки являются review flags, не hard-negative. Поиск должен находить как русские термины, так и технические идентификаторы (`lengthUTF8`, `ru_signal_score`, `domainWithoutWWWRFC`).

## Errors, audit and tests

Все ошибки MCP нормализуются существующим opaque boundary. Import tests используют только synthetic Markdown, in-memory object store и scanner. Обязательны red/green tests для parsing/line locators, immutable idempotency, malware fail-closed, project isolation, current version, hidden restricted chunks, MCP allowlist и response leakage.

Production verification включает импорт реального файла, контрольные запросы по трём различным разделам через MCP path, проверку отсутствия raw path/object key, health checks, secret scan и новый encrypted backup с isolated restore verification.
