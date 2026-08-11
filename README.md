# FBM Workspace

Закрытая рабочая система для проектов, задач, внутренних данных, безопасной оценки себестоимости и персонального MCP-доступа Codex.

## Что реализовано

MVP включает invite-only accounts, Argon2/TOTP/sessions, RBAC и object grants, русскоязычную рабочую область, append-only audit, quarantine/ClamAV files, изолированный Finance Engine, governed semantic queries, контролируемые exports и OAuth 2.1 MCP для персонального Codex. Production-контур предназначен для отдельной Linux VM на Mac mini и не должен использоваться как общий devbox.

Важно: raw-данные остаются в VM, но разрешённый вопрос и отфильтрованный MCP-ответ обрабатываются Codex/OpenAI. Индивидуальные зарплаты/ставки и exact finance физически отсутствуют в MCP tools; точные финансы доступны только OWNER через loopback origin и password+TOTP step-up.

## Локальная подготовка

Требуются Python 3.13 или 3.14, Docker с Compose и `uv`. Production Linux VM должна
иметь не менее 8 ГиБ RAM; из них ClamAV требуется минимум 3 ГиБ и предпочтительно
4 ГиБ. Среда с 2 ГиБ RAM не подходит для одновременного запуска полного стека.

```bash
uv sync --all-groups
uv run pytest
uv run ruff check .
uv run mypy packages services
```

Значения `.env.example` являются контрактом конфигурации. Production secrets создаются вне репозитория; пустые обязательные значения приводят к отказу запуска.

## Production operations

```bash
./scripts/check-secrets.sh
./infra/backup/backup.sh --env-file /etc/fbm/production.env
./infra/backup/restore.sh --env-file /etc/fbm/production.env \
  --target-compose-project fbm_restore_test --backup-id latest
./infra/backup/verify-restore.sh --env-file /etc/fbm/production.env \
  --target-compose-project fbm_restore_test
./scripts/update.sh --env-file /etc/fbm/production.env --image-tag <immutable-tag>
./scripts/rollback.sh --env-file /etc/fbm/production.env
```

Развёртывание: [`docs/deployment.md`](docs/deployment.md). Backup/restore: [`docs/backup-and-restore.md`](docs/backup-and-restore.md). Codex: [`docs/codex-mcp-setup.md`](docs/codex-mcp-setup.md).

## Документация

- [Master design](docs/superpowers/specs/2026-08-11-fbm-workspace-design.md)
- [Implementation plan](docs/superpowers/plans/2026-08-11-fbm-workspace-mvp.md)
- [Security invariants](docs/security-invariants.md)
- [Assumptions](docs/assumptions.md)
- [Architecture](docs/architecture.md)
- [Threat model](docs/threat-model.md)
- [RBAC](docs/rbac-matrix.md)
- [Data classification](docs/data-classification.md)
- [Finance Engine](docs/finance-engine.md)
- [Export policy](docs/export-policy.md)
- [Audit](docs/audit.md)
- [Server hardening](docs/server-hardening.md)
- [Incident response](docs/incident-response.md)
- [Admin runbook](docs/admin-runbook.md)
- [User guide](docs/user-guide.md)
- [Acceptance](docs/acceptance-test.md)
