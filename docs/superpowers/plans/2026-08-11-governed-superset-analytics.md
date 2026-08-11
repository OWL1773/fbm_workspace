# Governed Superset Analytics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Подключить два Superset к разрешённому семантическому каталогу FBM Workspace без раскрытия секретов и чувствительных полей.

**Architecture:** Django catalog остаётся единственной точкой авторизации. `SupersetAdapter` аутентифицируется по mounted credential file, разрешает только dataset ids из конфигурации источника, строит простой Superset query context из уже проверенного `QueryPlan` и возвращает только allowlisted rows.

**Tech Stack:** Python 3.13, Django 5.2, Pydantic 2, httpx, pytest, Docker Compose.

## Global Constraints

- Никаких production credentials/data в Git, fixtures, logs или документации.
- Никакого произвольного SQL и SQL expressions.
- Зарплаты, персональные ставки, auth credentials и пользовательские платежи не включать.
- Все внешние destinations и datasets должны быть явно разрешены.
- Реализация выполняется в текущей сессии без subagents согласно ограничению среды.

---

### Task 1: Superset adapter contract

**Files:**
- Modify: `services/workspace_web/tests/catalog/test_adapters.py`
- Modify: `services/workspace_web/apps/catalog/adapters/superset.py`

**Interfaces:**
- Consumes: `SupersetAdapter(config: Mapping[str, object], credential: str)` and `QueryPlan`.
- Produces: `execute(plan: QueryPlan) -> QueryResult` with no source metadata.

- [x] Write synthetic tests for login, CSRF, approved dataset translation, row projection and secret/SQL removal.
- [x] Run the focused tests and confirm failure because the old adapter treats credentials as a bearer token and calls a chart endpoint.
- [x] Implement JSON credential parsing, allowlisted dataset lookup, Superset query-context generation and strict result parsing.
- [x] Run the focused tests and confirm success.
- [x] Add negative tests for malformed credentials, unknown dataset, malformed rows and a mandatory rolling window. HTTP errors and redirects fail through the shared strict client path.
- [x] Run the complete catalog test suite.

### Task 2: Idempotent governed catalog provisioning

**Files:**
- Create: `services/workspace_web/apps/catalog/management/commands/provision_fbm_analytics.py`
- Create: `services/workspace_web/tests/catalog/test_provision_analytics.py`
- Modify: `docs/data-classification.md`
- Modify: `docs/admin-runbook.md`

**Interfaces:**
- Consumes: mounted credential paths and existing active users/projects.
- Produces: one analytics project, two Superset sources, four safe datasets, their fields, permissions and audit-safe configuration.

- [x] Write a failing command test proving idempotence, exact field allowlists and absence of forbidden config/fields.
- [x] Implement the command using idempotent writes, model validation and existing permission models.
- [x] Run twice in tests and verify identical object counts and grants to active users.
- [x] Document metric definitions, freshness and operational invocation.

### Task 3: Local production deployment and smoke test

**Files:**
- Create outside Git: two `0600` credential JSON files under the production data-source secret root.
- Create outside Git: `~/.codex/skills/fbm-analytics-semantic-layer/` with non-secret metric guidance.

**Interfaces:**
- Consumes: production Compose environment and Superset APIs.
- Produces: deployed catalog available through current Workspace/MCP tools.

- [x] Validate secret ownership/mode and JSON keys without printing values.
- [x] Build the new immutable application image and recreate affected services.
- [x] Run the provisioning command inside the production service.
- [x] Execute safe aggregate questions through the Workspace/MCP path and confirm no SQL, credentials or excluded fields are returned.
- [x] Run health, focused/full tests, static checks and secret scan.
- [x] Create and verify an encrypted production backup in an isolated restore project, then remove only the temporary restore state.
