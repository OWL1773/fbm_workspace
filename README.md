# FBM Workspace

Закрытая рабочая система для проектов, задач, внутренних данных, безопасной оценки себестоимости и персонального MCP-доступа Codex.

## Текущий этап

Реализация выполняется по проверяемому плану: [`docs/implementation-plan.md`](docs/implementation-plan.md). Production-контур предназначен для отдельной Linux VM на Mac mini и не должен использоваться как общий devbox.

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

## Документация

- [Master design](docs/superpowers/specs/2026-08-11-fbm-workspace-design.md)
- [Implementation plan](docs/superpowers/plans/2026-08-11-fbm-workspace-mvp.md)
- [Security invariants](docs/security-invariants.md)
- [Assumptions](docs/assumptions.md)
