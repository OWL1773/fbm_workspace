# RBAC matrix

Роль задаёт верхнюю границу. Для проекта или dataset дополнительно требуется персональный `ProjectPermission`/`DatasetPermission`; OWNER является единственным исключением object grant. Отозванный или неактивный пользователь всегда получает denial.

| Возможность | OWNER | ADMIN | MEMBER | AUDITOR |
|---|:---:|:---:|:---:|:---:|
| Вход в web | ✓ + MFA | ✓ + MFA | ✓ | ✓ |
| Просмотр выданного проекта | все | grant | grant | — |
| Изменение выданного проекта | все | grant | — | — |
| Метаданные/preview/query dataset | все | grant | grant | — |
| Запрос export | все | grant | grant | — |
| Approve export | ✓ | — | — | — |
| Team cost range | ✓ | grant/visible | grant/visible | — |
| Exact finance | local-only + password/TOTP | — | — | — |
| Security Center/audit | ✓ | — | — | read-only |
| Emergency lock | ✓ | — | — | — |
| Personal MCP | разрешённые scopes | разрешённые scopes | разрешённые scopes | только явно разрешённые read tools |

Bootstrap создаёт именно роли `OWNER`, `ADMIN`, `AUDITOR`, `MEMBER`. `MANAGER` и `SERVICE_ACCOUNT` из расширенной модели зарезервированы и в MVP автоматически не создаются.

## Permission codes

- Project: `project.view`, `project.edit`.
- Finance: `finance.summary`, `finance.detail` (последнее всё равно требует OWNER + local step-up).
- Data: `dataset.metadata`, `dataset.preview`, `dataset.query`, `dataset.export`.
- Export: `export.approve`.

Field grants ещё уже: `DatasetFieldGrant.can_view/can_filter`. Отсутствующее право не возвращает поле как `null`; поле не сериализуется.

## MCP scopes

`mcp:read`, `mcp:write`, `mcp:owner`. Scope не заменяет RBAC: gateway перед каждым tool call передаёт личного actor во внутренний API, где права проверяются заново. Записывающие tools требуют `idempotency_key` и подтверждение на стороне Codex.
