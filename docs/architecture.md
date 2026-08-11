# Архитектура FBM Workspace

## Назначение

FBM Workspace — закрытый рабочий контур для трёх сотрудников: проекты и задачи, управляемые запросы к корпоративным данным, безопасная командная себестоимость и персональный доступ из Codex. Production работает в отдельной Linux VM на Mac mini. Репозиторий и dev-среда не являются production-контуром.

```mermaid
flowchart LR
    U["Сотрудник"] -->|"HTTPS"| W["Web UI"]
    U --> C["Codex: личный аккаунт"]
    C -->|"OAuth 2.1 + MCP"| G["mcp-gateway"]
    W --> A["workspace-web"]
    G -->|"типизированный internal API"| A
    A --> P[("PostgreSQL: workspace/audit")]
    A --> F["finance-engine"]
    F --> PF[("PostgreSQL: finance")]
    A --> Q["query-worker"]
    Q --> S["Approved API / Superset / DB"]
    A --> E["export-worker"]
    E --> M[("Private MinIO")]
    B["backup job"] -->|"read-only"| P
    B -->|"read-only"| M
    B --> R[("Encrypted restic repository")]
```

## Доверительные границы

- Caddy — единственная опубликованная точка входа: `443` для web/MCP и `127.0.0.1:8443` для owner finance UI.
- `mcp-gateway` находится только в сети `app`; у него нет PostgreSQL, Redis, MinIO, source или finance credentials.
- `finance-engine` доступен только `workspace-web`, читает схему `finance` ролью `fbm_finance` и никогда не публикуется наружу.
- query/export workers подключаются к источникам через отдельные read-only identities. Произвольный SQL, shell, filesystem и env интерфейсы отсутствуют.
- backup-контейнер имеет только сеть `data`, DB-роль `fbm_backup`, MinIO read-only policy и зашифрованный restic repository. Docker socket не монтируется.
- Development не получает production `.env`, volumes, backup или host network.

## Где находятся и куда уходят данные

Raw-данные, файлы, ставки и ключи хранятся внутри VM и внешнего зашифрованного backup-носителя. Однако вопрос сотрудника и уже отфильтрованный результат MCP обрабатываются Codex/OpenAI. Поэтому система не обещает «полностью локальную LLM»: она гарантирует, что в этот канал попадают только разрешённые поля, ограниченные строки и безопасные агрегаты. Зарплаты, индивидуальные ставки, ключи и exact finance DTO отсутствуют в MCP-контракте физически.

## Основные потоки

1. Web: Caddy → Django session/CSRF/RBAC → объектное право → DTO → audit.
2. Codex: OAuth PKCE → персональный token → MCP scope → повторная проверка RBAC → allowlisted operation → redacted result → audit.
3. Analytics: semantic query → field/filter allowlist → parameterized read-only adapter → row/byte/time limits → result filtering.
4. Finance summary: product/month → Finance Engine → immutable snapshot → rounded range, минимум три contributors → team DTO.
5. Exact finance: только OWNER → host-only origin → password + TOTP step-up → no-store owner DTO.
6. Export: request → policy/approval → worker → formula sanitization → manifest/checksum → private object → one-time download grant.

## Отказоустойчивость

PostgreSQL и MinIO являются source of truth; Redis — только очередь/временные счётчики. Ежедневный restic backup содержит PostgreSQL custom dump, оба MinIO bucket, audit checkpoint, sanitized inventory и SHA-256 manifest. Восстановление всегда сначала выполняется в отдельном Compose project `fbm_restore_*`.
