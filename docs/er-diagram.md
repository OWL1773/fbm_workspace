# ER diagram

Диаграмма показывает основные связи; finance private tables отделены от Django operational models.

```mermaid
erDiagram
    ROLE ||--o{ USER : assigns
    ROLE }o--o{ PERMISSION : ceiling
    USER ||--o{ USER_SESSION : owns
    USER ||--o{ OAUTH_GRANT : owns
    USER ||--o{ PROJECT_PERMISSION : receives
    USER ||--o{ DATASET_PERMISSION : receives
    CLIENT ||--o{ PROJECT : owns
    PROJECT ||--o{ PROJECT_MEMBER : includes
    PROJECT ||--o{ SPECIFICATION : defines
    SPECIFICATION ||--o{ SPECIFICATION_VERSION : versions
    PROJECT ||--o{ TASK : contains
    TASK ||--o{ COMMENT : discusses
    PROJECT ||--o{ ATTACHMENT : stores
    DATA_SOURCE ||--o{ DATASET : exposes
    DATASET ||--o{ DATASET_FIELD : defines
    DATASET ||--o{ QUERY_JOB : executes
    DATASET ||--o{ EXPORT_REQUEST : exports
    EXPORT_REQUEST ||--o| EXPORT_APPROVAL : approves
    EXPORT_REQUEST ||--o| EXPORT_ARTIFACT : produces
    EXPORT_ARTIFACT ||--o{ DOWNLOAD_GRANT : authorizes
    FINANCE_POLICY_VERSION ||--o{ COST_SNAPSHOT : governs
    DATA_KEY ||--o{ COST_SNAPSHOT : encrypts
    USER ||--o{ AUDIT_EVENT : acts
    USER ||--o{ SECURITY_ALERT : triggers
```

Все публичные business ID — UUID; audit sequence и отдельные internal counters — bigint. Approved finance snapshots и audit events неизменяемы.
