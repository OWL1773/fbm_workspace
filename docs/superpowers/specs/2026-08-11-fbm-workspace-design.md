# FBM Workspace — master design specification

**Дата:** 2026-08-11  
**Статус:** утверждённый дизайн перед implementation plan  
**Цель:** production-ready MVP внутренней рабочей системы для команды из трёх человек

## 1. Контекст и принятые решения

FBM Workspace объединяет клиентские проекты, ТЗ, задачи, обсуждения, решения, файлы, datasets, оценки стоимости, controlled exports, аудит и MCP-доступ для Codex.

Система работает на Mac mini владельца. Production разворачивается в отдельной Linux VM через Docker Compose. Рабочая среда Codex, если она размещается на том же Mac mini, не получает production secrets, volumes, Docker socket, backup или доступ к production VM.

Исходное состояние workspace на момент проектирования: каталог пуст, Git-репозиторий отсутствует. Репозиторий инициализирован только после утверждения дизайна; legacy-код и мигрируемые данные отсутствуют.

Ключевые решения, согласованные с владельцем:

1. Сотрудники задают Codex произвольные вопросы на русском языке.
2. Codex преобразует вопрос в ограниченный semantic query; backend не принимает произвольный SQL.
3. MCP использует персональную OAuth-идентичность, а не общий токен проекта.
4. Исходные базы, документы и финансовые данные хранятся на Mac mini.
5. Codex/OpenAI получает только разрешённый минимальный результат MCP. Исходные finance-данные не передаются никогда.
6. Все активные сотрудники могут видеть командную сводку себестоимости продукта, если для продукта включён `team_visible_summary`.
7. Командная сводка возвращает округлённый диапазон. Точная себестоимость, ставки, зарплаты и formula trace доступны только OWNER в локальном web-интерфейсе.
8. Детальный finance-интерфейс не доступен через MCP даже OWNER.
9. Общий ChatGPT/Codex Project хранит инструкции и MCP configuration, но не внутреннюю базу знаний и не credentials.

## 2. Цели и границы MVP

### 2.1 Цели

- Персональная аутентификация и полная атрибуция действий.
- Backend authorization для каждого запроса, объекта и поля.
- Работа с проектами, ТЗ, задачами, обсуждениями, решениями и файлами.
- Безопасные оценки и сводки себестоимости без раскрытия индивидуальных значений.
- Data Catalog и свободные вопросы к разрешённым данным через Codex.
- Единый Export Gateway с approval, manifest, checksum и одноразовым скачиванием.
- Append-only tamper-evident аудит, security alerts, backup и restore verification.
- Воспроизводимое развертывание Docker Compose на Linux VM.

### 2.2 Не входят в MVP

- Публичное размещение приложения в интернете.
- Высокодоступный кластер из нескольких физических узлов.
- Произвольный SQL, shell или filesystem tool через MCP.
- Синхронизация всей базы знаний в ChatGPT/Codex Project.
- Доступ Codex к сырым finance-данным.
- Полностью локальная LLM. Разрешённые MCP-ответы обрабатываются Codex/OpenAI.
- Хранение миллиардов аналитических строк в operational PostgreSQL.

## 3. Модель развертывания и доверительные границы

```mermaid
flowchart LR
    Employee["Сотрудник"] --> Codex["Codex под личным аккаунтом"]

    subgraph MacMini["Mac mini владельца"]
        Dev["Рабочая зона Codex / dev"]

        subgraph Prod["Production Linux VM"]
            Caddy["Caddy: HTTPS"]
            Web["workspace-web"]
            MCP["mcp-gateway"]
            Policy["Query Policy"]
            Worker["export-worker"]
            Finance["finance-engine"]
            PG[("PostgreSQL")]
            Redis[("Redis")]
            MinIO[("MinIO")]
        end
    end

    Sources["API / Superset / PostgreSQL / ClickHouse / files"]
    Owner["OWNER на Mac mini"]

    Codex -->|"OAuth MCP"| Caddy
    Caddy --> MCP
    Caddy --> Web
    MCP --> Policy
    Policy --> Sources
    Web --> PG
    Worker --> Redis
    Worker --> MinIO
    Web --> Finance
    Finance --> PG
    Owner -->|"local-only + step-up"| Web

    Dev -. "нет production доступа" .-> Prod
    MCP -. "нет маршрута" .-> Finance
```

### 3.1 Внешняя поверхность

- `https://fbm.internal/` — командный web-интерфейс.
- `https://fbm.internal/mcp` — Streamable HTTP MCP.
- Оба адреса доступны только из LAN или Tailscale; публичный ingress отсутствует.
- Отдельный finance origin доступен только через host-only сеть Mac mini → Linux VM. Он не маршрутизируется в LAN/Tailscale.
- PostgreSQL, Redis, MinIO admin, Finance Engine и worker endpoints не публикуются.

### 3.2 Изоляция разработки

- Production VM запускается под выделенной непривилегированной системной учётной записью.
- Codex работает на компьютерах сотрудников или в отдельной dev VM/Unix-профиле.
- Devcontainer не получает production volumes, `.env`, host network или Docker socket.
- Используются только synthetic fixtures.
- Codex Remote не считается security boundary и не даёт команде доступ к production VM.

## 4. Компоненты

### 4.1 `workspace-web`

Django + Django REST Framework + server-rendered templates + HTMX + Tailwind CSS. Сервис отвечает за пользователей, сессии, RBAC, object permissions, рабочие сущности, data catalog, estimate orchestration, export workflow, owner UI и permission-aware internal API.

Основной UI не использует Django Admin как пользовательский интерфейс. Admin применяется только для ограниченных технических операций.

### 4.2 `finance-engine`

Внутренний FastAPI-сервис. Только он:

- подключается к raw finance tables;
- расшифровывает ставки, зарплаты и правила;
- создаёт immutable calculation snapshots;
- возвращает whitelisted team DTO или owner DTO;
- выполняет key generation, rotation и encrypted-record verification.

Сервис недоступен MCP напрямую и не публикуется через внешний Caddy route.

### 4.3 `mcp-gateway`

Streamable HTTP MCP-сервис с OAuth 2.1 authorization code + PKCE. Gateway:

- получает персональную идентичность и scopes;
- проверяет token expiry/revocation перед каждым вызовом;
- вызывает только permission-aware API `workspace-web`;
- ограничивает размер запросов и ответов;
- требует idempotency key для side-effecting tools;
- пишет AuditEvent для каждого вызова;
- возвращает correlation ID и generic errors;
- не имеет DB, MinIO или Finance Engine credentials.

### 4.4 `export-worker`

Celery worker использует Redis только как очередь. Он получает immutable export job, читает данные через разрешённый adapter, очищает formula-injection payloads, создаёт artifact и manifest, считает checksum и сохраняет объект в приватном MinIO.

### 4.5 Хранилища и reverse proxy

- PostgreSQL: operational data, finance data и audit в отдельных схемах/ролях.
- Redis: очередь и ограниченные ephemeral counters; не является source of truth для прав.
- MinIO: private buckets по классификации, attachments, exports и backup staging.
- Caddy: TLS, route isolation, request-size limits, rate limits, CSP и secure headers.

## 5. Идентичность, аутентификация и сессии

- Invite-only accounts; shared login запрещён.
- Argon2id password hashing.
- TOTP MFA и single-use recovery codes.
- MFA обязателен OWNER и ADMIN; owner может включить обязательный MFA для всех.
- Login throttling, temporary lock и security alert после порога.
- DB-backed `UserSession` хранит session ID hash, IP, user-agent, fingerprint, last activity, idle deadline и absolute deadline.
- Session rotation после login/MFA предотвращает fixation.
- Secure, HttpOnly, SameSite cookies и CSRF для browser flows.
- Отзыв пользователя, роли или сессии применяется немедленно; authorization decision не кэшируется дольше одного запроса.
- SERVICE_ACCOUNT не может войти в web.

### 5.1 Finance step-up

OWNER входит в local-only finance origin, повторно вводит пароль и TOTP, после чего получает отдельную sensitive-session на 15 минут. Sensitive-session:

- привязана к исходной web-session и fingerprint;
- закрывается при logout, блокировке или отзыве основной сессии;
- проверяется повторно перед изменением ставок, правил и key rotation;
- выставляет `Cache-Control: no-store`;
- создаёт отдельные audit events.

### 5.2 MCP credentials

Основной путь — OAuth 2.1 authorization code + PKCE. Access и refresh tokens — random opaque values высокой энтропии; в PostgreSQL сохраняются только versioned password-hash representations. Access token короткоживущий, refresh token ротируется при использовании, а reuse старого refresh token отзывает token family и создаёт SecurityAlert.

Для локального Codex CLI допускается персональный bearer token как fallback. Он показывается один раз при создании, хранится только в виде безопасного хеша, имеет scopes, `expires_at`, `last_used_at`, `last_used_ip` и немедленный revoke. Shared project configuration никогда не содержит OAuth credential или bearer token.

## 6. RBAC и объектные права

Базовые роли: OWNER, ADMIN, MANAGER, MEMBER, AUDITOR, SERVICE_ACCOUNT. Роль задаёт верхнюю границу, но доступ к объекту проверяется отдельно.

### 6.1 Объектные права

- `ProjectPermission`: view, edit, manage_members, financial_summary, approve_estimate, export, approve_export.
- `DatasetPermission`: view_metadata, preview, allowed_fields, export, approve_export.
- Любой query сначала ограничивает queryset доступными UUID; lookup чужого UUID возвращает generic not-found/denied и audit event.
- Permission revocation инвалидирует sessions/tokens where required и действует на следующем запросе.

### 6.2 Командная себестоимость

- Любой активный human account может получить summary для продукта с `team_visible_summary=true`.
- OWNER может отключить summary для отдельного продукта.
- Ответ содержит только диапазон, период, total effort, безопасные категории расходов, calculation status и policy version.
- `financial_details` доступен только OWNER и только local-only web + step-up.
- SERVICE_ACCOUNT и background jobs не получают human finance access автоматически.

## 7. Рабочая модель данных и UI

Группы сущностей:

1. Identity: User, Role, Permission, ProjectPermission, DatasetPermission, UserSession, MfaDevice, RecoveryCode, ApiToken.
2. Workspace: Client, Project, ProjectMember, Specification, SpecificationVersion, Task, TaskChecklistItem, Comment, Discussion, Decision, Attachment.
3. Data: Dataset, DatasetField, DataSource, QueryTemplate, QueryJob.
4. Finance: Estimate, EstimateVersion, EstimatePublicInput, EstimatePublicResult, FinancePolicy, FinancePolicyVersion, SensitiveRate, SensitiveCostRule, EstimatePrivateResult.
5. Export: ExportRequest, ExportApproval, ExportArtifact, DownloadGrant.
6. Control: AuditEvent, SecurityAlert, BackupRecord.

Публичные identifiers — UUID. Времена хранятся UTC и отображаются в timezone пользователя. Optimistic version field применяется к редактируемым и approval-sensitive объектам.

Основные русскоязычные страницы:

- dashboard;
- активные проекты и история проекта;
- мои задачи;
- ТЗ и версии;
- обсуждения и решения;
- файлы;
- datasets и preview;
- estimates и командная сводка;
- export requests;
- sessions и MCP connections;
- owner-only Security Center, finance и backup status.

## 8. Свободные вопросы через Codex

Пользователь пишет естественный вопрос. Codex выполняет управляемую последовательность:

1. Получает список доступных datasets и безопасные metadata.
2. Выбирает dataset и строит semantic query из metric, dimensions, filters, ordering и limit.
3. Передаёт structured request в MCP tool.
4. Backend заново проверяет actor, project, dataset, fields, filters, row/byte/time limits.
5. Adapter компилирует semantic query в parameterized read-only operation.
6. Ответ проходит field filtering, masking, size limits и audit.

Backend не принимает SQL от пользователя или модели. Неизвестные dimensions/filters отклоняются. Ambiguous question приводит к безопасному уточнению, а не к расширению доступа.

Пример:

```json
{
  "dataset": "channels",
  "metrics": ["count"],
  "filters": {
    "platform": "youtube",
    "status": "active"
  }
}
```

### 8.1 Data Source Adapter

Единый interface включает metadata discovery, estimate, preview и execute. MVP предоставляет:

- existing HTTP API adapter;
- approved Superset dataset/chart adapter без SQL Lab credentials;
- read-only PostgreSQL adapter;
- MinIO/file dataset adapter;
- ClickHouse read-only skeleton;
- deterministic mock adapter.

Каждый adapter применяет timeout, row/byte limit и read-only credentials. Operational PostgreSQL хранит только catalog, permissions, templates, jobs и history.

### 8.2 MCP tools

Read tools покрывают проекты, задачи, ТЗ, knowledge search, datasets, preview, cost summary, export status и user activity. Write tools покрывают задачи, комментарии, discussions, drafts и export requests. Owner MCP tools могут управлять exports и блокировками, но не возвращают finance details.

Write tools маркируются side-effecting и требуют подтверждения Codex. Arbitrary shell, SQL, filesystem, MinIO, env, backup и finance tools отсутствуют.

## 9. Finance Engine и защита от вывода ставок

### 9.1 Расчёты

Каждый пересчёт создаёт immutable snapshot с public input, finance policy version, public result, encrypted private result, actor, reason, timestamp и checksum. После APPROVED версия неизменяема; корректировка создаёт новую версию.

Team DTO физически не содержит private fields. Owner DTO сериализуется только на local-only owner route. DTO classes, endpoints и tests разделены.

### 9.2 Командный диапазон

По умолчанию:

- расчёт основан на реальных затратах внутри Finance Engine;
- default rounding step равен 25 000 RUB;
- Finance Engine вычисляет `half_width = max(rounding_step, exact_total × 0.05)`, затем округляет lower bound вниз, а upper bound вверх до шага; поэтому диапазон имеет ширину не менее 50 000 RUB и не менее 10% от exact total;
- период не короче закрытого календарного месяца;
- разбивка labor cost скрыта, если скрытых компонентов меньше трёх;
- конкретный сотрудник не является входным параметром team calculation;
- summary использует approved service templates и snapshots, а не live what-if endpoint.

OWNER может изменить threshold, rounding и видимость агрегатов. Изменение создаёт новую policy version и audit event.

### 9.3 Differential probing

- Rate limit на пересчёты estimate и summary.
- Нельзя произвольно менять один скрытый компонент через MCP.
- Детектор последовательных близких запросов.
- SecurityAlert при probing pattern.
- Подозрительный запрос может вернуть более широкий диапазон или denial.
- Тест сравнивает два разрешённых ответа и подтверждает, что скрытая ставка не восстанавливается простым вычитанием.

## 10. Data classification, preview и файлы

Классы: INTERNAL, CONFIDENTIAL, RESTRICTED. Classification определяет доступные fields, masking, preview limit, export policy и retention.

Preview:

- field filtering выполняется до serialization;
- скрытые поля отсутствуют, а не равны `null`;
- row limit и byte limit применяются backend;
- чувствительные значения маскируются;
- HTML preview получает watermark с user, time и session ID;
- `Cache-Control: no-store` и audit обязательны.

Attachments:

- нормализованное server-generated object key исключает path traversal;
- extension не считается MIME evidence;
- allowlist MIME и magic-byte validation;
- size limits, quarantine и scan через изолированный ClamAV service перед публикацией объекта;
- checksum, uploader, project, classification и download log;
- архивы проверяются на zip bomb limits перед обработкой.

## 11. Export Gateway

Export policy возвращает DENY, ALLOW_SMALL_EXPORT или REQUIRE_OWNER_APPROVAL. Approval выполняется транзакционно с row lock и version check.

Worker создаёт CSV, XLSX, JSONL или ZIP, manifest и checksum. CSV/XLSX formula cells экранируются. XLSX включает лист «Сведения о выгрузке»; CSV поставляется с отдельным manifest.

Artifact хранится в private MinIO. Пользователь получает application-signed one-time DownloadGrant, а не постоянный MinIO URL. При скачивании Django:

1. блокирует grant строку;
2. повторно проверяет пользователя, project/dataset permission, block status и expiry;
3. атомарно помечает grant использованным;
4. проксирует объект из MinIO;
5. пишет audit event.

MCP может создать export request и показать status/безопасное описание, но не скачивает raw artifact.

## 12. Audit и Security Center

AuditEvent хранится в отдельной схеме. Приложение вызывает единственную insert-only DB function. Функция под transaction advisory lock получает последний hash, вычисляет новый hash и вставляет событие. Прямые `INSERT`, `UPDATE`, `DELETE` таблицы отозваны у application roles; изменение и удаление дополнительно блокируются trigger.

Audit metadata проходит allowlist/redaction и никогда не содержит passwords, TOTP secrets, access tokens, salaries, rates, finance keys или confidential file contents.

Security Center показывает events, filters, reports, alerts, audit-chain verification и backup status. Emergency lock атомарно:

- блокирует пользователя;
- отзывает web sessions и MCP tokens;
- отменяет незавершённые exports;
- инвалидирует DownloadGrants;
- создаёт audit event.

## 13. Криптография и секреты

Finance Engine использует envelope encryption на базе стандартной библиотеки `cryptography` и AES-256-GCM:

- master key находится в read-only secret mount вне repository и DB;
- versioned DEK шифрует finance payloads;
- master key оборачивает DEK;
- каждый AEAD operation использует уникальный 96-bit nonce и authenticated context;
- ciphertext содержит algorithm/version metadata, но не key material.

`generate-master-key` записывает ключ только в явно указанный защищённый файл с mode `0600`, не выводит его в stdout и не перезаписывает существующий файл. `rotate-finance-key` и `verify-encrypted-records` не логируют plaintext/key material.

Production `.env`, master keys, OAuth secrets, backup credentials и DB passwords не находятся в Git или devcontainer.

## 14. Ошибки, логирование и hardening

- DEBUG=false в production.
- Generic 4xx/5xx responses, correlation ID и отсутствие stack trace.
- Structured JSON logs с field allowlist, newline normalization и redaction.
- CSP, frame protection, X-Content-Type-Options, Referrer-Policy, secure cookies и no-store для sensitive responses.
- Rate limits для login, MFA, MCP, preview, estimate, export и downloads.
- SSRF allowlist для data-source endpoints; DNS/IP validation до соединения и после redirect.
- Parameterized queries и запрет DDL/DML.
- Object/field authorization непосредственно перед serialization и download.
- Metrics содержат counts/durations/status, но не prompts, query results или finance values.

## 15. Backup и восстановление

Ежедневная job:

- создаёт consistent PostgreSQL dump;
- резервирует MinIO metadata и objects;
- сохраняет sanitized configuration inventory;
- сохраняет audit-chain checkpoint;
- передаёт данные в encrypted restic repository на отдельном физическом носителе;
- записывает BackupRecord и проверяет checksums.

Retention задаётся grandfather-father-son policy. По умолчанию: 7 daily, 5 weekly, 12 monthly. Не реже одного раза в месяц автоматизированный тест восстанавливает synthetic environment и проверяет DB roles, audit chain и выборочные object checksums. Цели: RPO 24 часа, RTO 4 часа.

Копия master key резервируется отдельно от data backup по owner-only runbook.

## 16. Тестирование и verification gates

Стек: pytest, Django test/API client, FastAPI client, integration tests с real PostgreSQL roles/Redis/MinIO, Playwright, Ruff, type checking, dependency audit и secret scan.

Обязательные security tests включают все 25 сценариев исходного задания. Дополнительные gates:

- OAuth identity не смешивается между пользователями.
- Shared project config не содержит credential.
- Finance origin недоступен с team network interface.
- Team cost summary не сериализует owner DTO.
- MCP schema не раскрывает finance field names.
- Revocation применяется в текущем request path без stale authorization cache.
- Audit append function корректна при concurrent writes.
- Metrics и logs не содержат synthetic canary secrets.

Work считается complete только при наличии свежих результатов lint, type check, unit, integration, Playwright, dependency/secret audit и restore test.

## 17. Этапы реализации

1. Design and governance documents.
2. Monorepo, Compose, identity, MFA, workspace entities, files и base audit.
3. Finance schema/service, encryption, estimates, owner step-up и inference protection.
4. Data Catalog, adapters, preview, Export Gateway, worker, MinIO и downloads.
5. MCP OAuth gateway, tools, Codex profiles и integration tests.
6. Security Center, alerts, emergency lock, audit verification и backup status.
7. Hardening, dependency review, negative tests, restore verification и production runbooks.

Каждый этап завершается documentation update, verification commands, focused commit и clean git status.

## 18. Assumptions

- Команда состоит из трёх активных пользователей, но модель прав не ограничена тремя accounts.
- Mac mini работает постоянно, подключён к питанию и имеет достаточно RAM/storage для Linux VM.
- Владелец управляет macOS/hypervisor и является единственным production administrator.
- Tailscale используется как default private-network option, если LAN недостаточно.
- Existing API и Superset предоставят read-only technical accounts или approved dataset endpoints.
- Внешний backup-носитель доступен по расписанию и физически отделён от основного диска.
- Разрешённые MCP results могут обрабатываться Codex/OpenAI; raw finance data, secrets и unrestricted datasets не передаются.
- Для ChatGPT/Codex используется отдельная personal identity каждого сотрудника; shared account запрещён.

## 19. Остаточные риски

- Один физический Mac mini остаётся single point of failure; backup уменьшает потерю данных, но не обеспечивает HA.
- Компрометация owner macOS account может обойти VM-level isolation; нужны FileVault, MFA, patching и физическая защита.
- Разрешённые агрегаты могут давать косвенные сведения. Диапазоны, minimum threshold, snapshots и probing alerts снижают, но не устраняют inference risk полностью.
- Результаты, возвращённые MCP, покидают Mac mini для обработки Codex. Для данных с требованием zero egress Codex tools должны возвращать denial.
- Malware scanning снижает риск вредоносных файлов, но не доказывает их безопасность.
- RPO/RTO зависят от дисциплины смены внешнего носителя и успешных restore tests.

## 20. Критерий перехода к implementation plan

Письменная спецификация должна пройти проверку владельца. После подтверждения создаётся file-by-file implementation plan с TDD-задачами, точными verification commands и commit boundaries. До этого scaffolding и implementation не выполняются.
