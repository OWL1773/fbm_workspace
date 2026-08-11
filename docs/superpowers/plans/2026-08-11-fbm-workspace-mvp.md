# FBM Workspace MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a deployable internal workspace whose web, data-query, export and Codex MCP paths enforce the same personal identity and never expose raw finance data.

**Architecture:** A Django web/API service orchestrates object-aware business operations; isolated FastAPI Finance Engine owns raw finance tables and an MCP resource server exposes only permission-aware Django operations. PostgreSQL schemas/roles, private MinIO, Redis/Celery and Caddy are composed inside an isolated Linux VM, with only private HTTPS web and MCP routes exposed.

**Tech Stack:** Production Python 3.13 (development also supports 3.14); Django 5.2 LTS; Django REST Framework 3.18; FastAPI 0.141/Pydantic 2.13; Celery 5.6; MCP Python SDK 2.x Streamable HTTP; PostgreSQL 18; Redis; MinIO; Caddy 2.x; HTMX 2; Tailwind CSS 4; Alpine.js 3; pytest; Playwright; Ruff; mypy; Bandit; pip-audit.

## Global Constraints

- Store all timestamps in UTC and render them in the user's timezone.
- Use UUIDs for public identifiers and never authorize by hidden frontend state.
- Unauthorized fields must be absent from serialized output and HTML.
- `workspace-web` and `mcp-gateway` must have no PostgreSQL privilege or network route to raw finance data.
- MCP, web and worker actions use personal or explicitly scoped service identities and create audit events.
- No shared accounts, shared MCP credentials, arbitrary SQL, shell or filesystem MCP tools.
- Team product-cost summaries are outward-rounded ranges; exact finance details are local-only OWNER web data after password plus TOTP step-up.
- Production secrets, real client data, salaries and credentials never enter Git, fixtures or devcontainer.
- Every implementation step follows red-green-refactor and every milestone ends with lint, types, tests and documentation.
- Production publishes only HTTPS web and HTTPS MCP; PostgreSQL, Redis, MinIO admin, Finance Engine and worker ports remain private.

## Planned file map

```text
AGENTS.md                              Repository safety and verification rules
README.md                              Operator-facing setup and commands
pyproject.toml                         Shared Python dependency and tool configuration
uv.lock                                Reproducible Python dependency lock
compose.yaml                           Production topology
compose.dev.yaml                       Synthetic local development topology
.env.example                           Non-secret configuration contract
.devcontainer/                         Unprivileged synthetic development environment
infra/caddy/Caddyfile                  Private HTTPS routes and security headers
infra/postgres/init/                   Schemas, roles, grants and audit append function
infra/backup/                          Encrypted backup/restore/verification scripts
packages/fbm_common/                   Correlation IDs, redaction, DTOs and typed clients
services/workspace_web/                Django web/API/auth/RBAC/workspace/catalog/export UI
services/finance_engine/               FastAPI finance/encryption/calculation service
services/mcp_gateway/                  OAuth-protected MCP resource server and tools
services/export_worker/                Separate Celery deployment image with export-only runtime command
tests/integration/                     Cross-service and real-privilege security tests
tests/e2e/                             Playwright acceptance flows
docs/                                  Architecture, security and operator documentation
examples/codex/                        Credential-free team/owner Codex profiles
```

---

### Task 1: Repository foundation and enforceable project rules

**Files:**
- Create: `AGENTS.md`, `README.md`, `pyproject.toml`, `.python-version`, `.env.example`
- Create: `packages/fbm_common/pyproject.toml`, `packages/fbm_common/src/fbm_common/__init__.py`
- Create: `packages/fbm_common/src/fbm_common/redaction.py`, `packages/fbm_common/src/fbm_common/correlation.py`
- Test: `packages/fbm_common/tests/test_redaction.py`, `packages/fbm_common/tests/test_correlation.py`
- Create: `docs/assumptions.md`, `docs/security-invariants.md`

**Interfaces:**
- Produces: `redact_mapping(value: Mapping[str, object]) -> dict[str, object]`
- Produces: `new_correlation_id() -> uuid.UUID` and `parse_correlation_id(value: str | None) -> uuid.UUID`

```python
SENSITIVE_KEYS = frozenset({"password", "token", "salary", "rate", "secret"})

def redact_mapping(value: Mapping[str, object]) -> dict[str, object]: ...
def new_correlation_id() -> uuid.UUID: ...
def parse_correlation_id(value: str | None) -> uuid.UUID: ...
```

- [x] **Step 1: Add failing common-security tests.** Assert recursive removal of `password`, `token`, `salary`, `rate`, `secret`, newline normalization, valid UUID parsing and replacement of invalid IDs.
- [x] **Step 2: Run `python -m pytest packages/fbm_common/tests -q` and confirm import failures.**
- [x] **Step 3: Add focused implementations.** Use an immutable lower-case deny-key set, recurse through mappings/lists, replace sensitive values with `"[REDACTED]"`, and generate UUIDv7 when available with UUIDv4 fallback.
- [x] **Step 4: Add the root dependency/tool configuration.** Configure Python `>=3.13,<3.15`, Django `>=5.2,<5.3`, DRF `>=3.18,<3.19`, FastAPI `>=0.141,<0.142`, Celery `>=5.6,<5.7`, MCP `>=2,<3`, pytest, Ruff, mypy, Bandit and pip-audit; production containers remain pinned to Python 3.13; create `uv.lock`.
- [x] **Step 5: Write repository rules and initial documentation.** `AGENTS.md` must contain architecture boundaries, migration rules, logging bans, mandatory authorization tests and exact verification commands.
- [x] **Step 6: Run `ruff check .`, `mypy packages/fbm_common`, and common tests; commit `chore: establish secure monorepo foundation`.**

### Task 2: Compose topology and database privilege boundaries

**Files:**
- Create: `compose.yaml`, `compose.dev.yaml`
- Create: `infra/postgres/init/001-create-roles.sql`, `002-create-schemas.sql`, `003-audit-append.sql`, `004-verify-privileges.sql`
- Create: `infra/caddy/Caddyfile`
- Create: `services/workspace_web/Dockerfile`, `services/finance_engine/Dockerfile`, `services/mcp_gateway/Dockerfile`, `services/export_worker/Dockerfile`, `infra/backup/Dockerfile`
- Create: `.devcontainer/devcontainer.json`, `.devcontainer/Dockerfile`
- Test: `tests/integration/test_database_privileges.py`, `tests/integration/test_compose_surface.py`

**Interfaces:**
- Produces DB roles: `fbm_migrator`, `fbm_workspace`, `fbm_finance`, `fbm_audit_writer`, `fbm_readonly_adapter`
- Produces schemas: `workspace`, `finance`, `audit`
- Produces function: `audit.append_event(jsonb) -> uuid`

```sql
REVOKE ALL ON SCHEMA finance, audit FROM PUBLIC;
GRANT USAGE ON SCHEMA workspace TO fbm_workspace;
GRANT USAGE ON SCHEMA finance TO fbm_finance;
CREATE FUNCTION audit.append_event(payload jsonb) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, audit;
```

- [x] **Step 1: Write failing privilege tests.** Connect as each role and assert `fbm_workspace` cannot select `finance.sensitive_rate`, `fbm_finance` cannot select unrelated workspace business tables, and audit writer cannot update/delete.
- [x] **Step 2: Write failing topology inspection.** Parse both Compose files and assert only Caddy publishes host ports and production services use internal networks.
- [x] **Step 3: Add SQL bootstrap.** Revoke `PUBLIC` schema privileges; grant exact schema usage; implement audit append under `SECURITY DEFINER`, fixed `search_path`, transaction advisory lock and SHA-256 hash chaining; add immutable update/delete trigger.
- [x] **Step 4: Add production and development Compose definitions.** Run `export-worker` as a distinct Celery service with no published port and only the credentials needed for Redis, internal Django/adapter APIs and export MinIO prefix. Include healthchecks for PostgreSQL, Redis, MinIO, ClamAV, web, finance, MCP and worker; do not mount Docker socket or production env into devcontainer.
- [x] **Step 5: Add Caddy routes.** Route `/mcp` only to gateway and all other team routes to Django, set CSP/security/no-store headers for sensitive paths, restrict body size and disable the admin API listener.
- [x] **Step 6: Start dependencies, run privilege/topology tests, run `docker compose config --quiet`, and commit `feat: enforce runtime and database isolation`.**

### Task 3: Django security kernel, users, sessions and MFA

**Files:**
- Create: `services/workspace_web/manage.py`, `services/workspace_web/config/settings/base.py`, `services/workspace_web/config/settings/dev.py`, `services/workspace_web/config/settings/production.py`
- Create: `services/workspace_web/config/urls.py`, `services/workspace_web/config/wsgi.py`, `services/workspace_web/config/asgi.py`, `services/workspace_web/config/celery.py`
- Create: `services/workspace_web/apps/accounts/models.py`, `services/workspace_web/apps/accounts/services.py`, `services/workspace_web/apps/accounts/views.py`, `services/workspace_web/apps/accounts/urls.py`
- Create: `services/workspace_web/apps/security/middleware.py`, `services/workspace_web/apps/security/permissions.py`
- Create: initial migrations under `services/workspace_web/apps/*/migrations/`
- Test: `services/workspace_web/tests/accounts/test_login_mfa.py`, `test_sessions.py`, `test_step_up.py`, `test_rbac.py`

**Interfaces:**
- Produces: `User`, `UserSession`, `MfaDevice`, `RecoveryCode`, `Role`, `Permission`, `ProjectPermission`, `DatasetPermission`
- Produces: `authorize(actor: User, action: str, obj: object | None) -> AuthorizationDecision`
- Produces: `require_sensitive_session(request) -> SensitiveSession`

```python
@dataclass(frozen=True, slots=True)
class AuthorizationDecision:
    allowed: bool
    reason_code: str

def authorize(actor: User, action: str, obj: object | None) -> AuthorizationDecision: ...
def require_sensitive_session(request: HttpRequest) -> SensitiveSession: ...
```

- [x] **Step 1: Write failing tests for invite-only login, Argon2id, mandatory OWNER/ADMIN MFA, recovery-code single use, throttling and session revocation.**
- [x] **Step 2: Write failing authorization tests for role ceiling plus object grants and immediate permission revocation.**
- [x] **Step 3: Implement custom UUID User, role/permission models and DB-backed sessions with idle/absolute deadlines.**
- [x] **Step 4: Implement TOTP enrollment/verification, encrypted TOTP secret storage, hashed recovery codes and rate-limited auth flows.**
- [x] **Step 5: Implement sensitive-session step-up bound to owner, base session and fingerprint for 15 minutes; add no-store middleware.**
- [x] **Step 6: Add management commands `bootstrap-owner`, `invite-user`, `revoke-user-access`; commands must not print secrets.**
- [x] **Step 7: Run account/security tests, Django checks and migrations; commit `feat: add personal identity mfa and object authorization`.**

### Task 4: Workspace business entities and Russian HTMX interface

**Files:**
- Create: `services/workspace_web/apps/workspace/models/base.py`, `clients.py`, `projects.py`, `specifications.py`, `tasks.py`, `discussions.py`
- Create: `services/workspace_web/apps/workspace/services/projects.py`, `tasks.py`, `comments.py`, `specifications.py`
- Create: `services/workspace_web/apps/workspace/views/dashboard.py`, `projects.py`, `tasks.py`, `specifications.py`
- Create: `services/workspace_web/apps/workspace/api/serializers.py`, `views.py`, `urls.py`
- Create: `services/workspace_web/templates/base.html`, `services/workspace_web/templates/workspace/dashboard.html`, `project_list.html`, `project_detail.html`, `task_detail.html`, `specification_detail.html`
- Create: `services/workspace_web/static/src/input.css`, `services/workspace_web/static/src/app.js`
- Test: `services/workspace_web/tests/workspace/test_project_access.py`, `test_tasks.py`, `test_spec_versions.py`, `test_discussions.py`

**Interfaces:**
- Produces models: `Client`, `Project`, `ProjectMember`, `Specification`, `SpecificationVersion`, `Task`, `TaskChecklistItem`, `Comment`, `Discussion`, `Decision`
- Produces service functions: `projects_for(user)`, `create_task(actor, command)`, `add_comment(actor, command)`

```python
def projects_for(user: User) -> QuerySet[Project]: ...
def create_task(actor: User, command: CreateTaskCommand) -> Task: ...
def add_comment(actor: User, command: AddCommentCommand) -> Comment: ...
```

- [x] **Step 1: Write failing IDOR and field-absence tests for project list/detail, tasks, specifications and discussions.**
- [x] **Step 2: Implement UUID/timestamp/version base models and project-scoped query services; do not expose unrestricted model managers to views.**
- [x] **Step 3: Implement immutable specification versions, task checklists, @mentions, comment edit history, conversion of a discussion message into a task, pinned decisions and activity events.**
- [x] **Step 4: Implement DRF serializers with explicit field allowlists and HTMX views that consume the same service layer.**
- [x] **Step 5: Build Russian dashboard/project/task/specification templates with desktop-first responsive navigation, PostgreSQL full-text search, pagination, filters and empty/error states.**
- [x] **Step 6: Compile Tailwind, run Django/workspace tests and Playwright smoke navigation; commit `feat: deliver project workspace workflows`.**

### Task 5: Append-only audit, files and Security Center kernel

**Files:**
- Create: `services/workspace_web/apps/audit/models.py`, `writer.py`, `verify.py`
- Create: `services/workspace_web/apps/files/models.py`, `services.py`, `views.py`
- Create: `services/workspace_web/apps/security_center/models.py`, `rules.py`, `views.py`
- Test: `services/workspace_web/tests/audit/test_chain.py`, `tests/files/test_uploads.py`, `tests/security_center/test_alerts.py`

**Interfaces:**
- Produces: `append_audit_event(event: AuditEventInput) -> UUID`
- Produces: `verify_audit_chain() -> AuditVerificationResult`
- Produces: `quarantine_upload(actor, upload, project) -> Attachment`
- Produces: `evaluate_security_rules(event) -> list[SecurityAlert]`

```python
class AuditEventInput(BaseModel):
    actor_user_id: UUID | None
    actor_channel: ActorChannel
    action: str
    resource_type: str
    resource_id: UUID | None
    status: EventStatus
    correlation_id: UUID
    metadata: dict[str, object] = Field(default_factory=dict)
```

- [x] **Step 1: Write failing tests for audit concurrent append, update/delete denial, metadata redaction and chain tamper detection.**
- [x] **Step 2: Write failing upload tests for traversal names, MIME spoofing, oversized files, zip bombs, quarantine and blocked download.**
- [x] **Step 3: Implement audit writer through the DB append function and a verifier that recomputes canonical event hashes.**
- [x] **Step 4: Implement private MinIO storage, server-generated object keys, magic-byte inspection, ClamAV scan workflow, checksums and authorization-at-download.**
- [x] **Step 5: Implement SecurityAlert rules and atomic emergency-lock kernel.** It revokes the currently available sessions and object grants; OAuth-token revocation and export cancellation attach to the same transaction when those models are introduced in Tasks 8–9.
- [x] **Step 6: Add owner/auditor read-only Security Center pages and reports; run audit/file/alert tests; commit `feat: add tamper evident audit and secure files`.**

### Task 6: Finance Engine, envelope encryption and safe summaries

**Files:**
- Create: `packages/fbm_common/src/fbm_common/finance_dto.py`
- Create: `services/finance_engine/app/main.py`, `config.py`, `crypto.py`, `models.py`, `repositories.py`, `calculator.py`, `policies.py`, `api.py`
- Create: `services/workspace_web/apps/estimates/models.py`, `services.py`, `views.py`, `api.py`
- Test: `services/finance_engine/tests/test_crypto.py`, `test_calculator.py`, `test_inference_policy.py`
- Test: `services/workspace_web/tests/estimates/test_finance_boundary.py`, `test_owner_details.py`

**Interfaces:**
- Produces DTOs: `TeamCostSummary`, `TeamEstimateResult`, `OwnerEstimateResult`
- Produces internal endpoints: `POST /internal/v1/estimates/calculate-team`, `POST /internal/v1/estimates/{id}/owner-result`
- Produces commands: `generate-master-key`, `rotate-finance-key`, `verify-encrypted-records`

```python
class TeamCostSummary(BaseModel):
    product_id: UUID
    period: date
    cost_min: Decimal
    cost_max: Decimal
    currency: Literal["RUB"]
    policy_version: UUID

def build_team_cost_summary(snapshot: PrivateCostSnapshot, policy: FinancePolicy) -> TeamCostSummary: ...
```

- [x] **Step 1: Write failing AEAD tests for unique nonce, context binding, wrong-key failure, key versioning and no plaintext/key output.**
- [x] **Step 2: Implement AES-256-GCM envelope encryption with a versioned wrapped DEK and read-only master-key mount.**
- [x] **Step 3: Write failing calculation tests for immutable snapshots, policy version, approved-version immutability and outward-rounded team ranges.**
- [x] **Step 4: Implement finance repositories and calculator; keep private and team result types in separate modules and serializers.**
- [x] **Step 5: Write and pass differential-probing tests: contributor threshold, monthly snapshot only, rate limit and near-identical-input alert.**
- [x] **Step 6: Implement Django estimate orchestration and local-only OWNER detail view guarded by role plus step-up; assert private canary values are absent from team HTML/API/logs.**
- [x] **Step 7: Run finance, Django boundary, DB privilege and log-canary tests; commit `feat: isolate finance and expose safe cost ranges`.**

### Task 7: Data Catalog and governed semantic query adapters

**Files:**
- Create: `services/workspace_web/apps/catalog/models.py`, `permissions.py`, `query_schema.py`, `policy.py`, `views.py`, `api.py`
- Create: `services/workspace_web/apps/catalog/adapters/base.py`, `http_api.py`, `postgres.py`, `superset.py`, `file.py`, `clickhouse.py`, `mock.py`
- Test: `services/workspace_web/tests/catalog/test_field_filtering.py`, `test_query_policy.py`, `test_adapters.py`, `test_preview.py`

**Interfaces:**
- Produces: `SemanticQuery(dataset_id, metrics, dimensions, filters, order_by, limit)`
- Produces: `QueryPlan`, `QueryResult`, `DataSourceAdapter`
- Produces: `plan_query(actor, query) -> QueryPlan` and `execute_plan(actor, plan) -> QueryResult`

```python
class SemanticQuery(BaseModel):
    dataset_id: UUID
    metrics: list[str] = Field(min_length=1, max_length=10)
    dimensions: list[str] = Field(default_factory=list, max_length=10)
    filters: list[SemanticFilter] = Field(default_factory=list, max_length=25)
    order_by: list[SemanticOrder] = Field(default_factory=list, max_length=5)
    limit: int = Field(default=100, ge=1, le=1000)
```

- [x] **Step 1: Write failing schema tests that reject SQL strings, unknown fields/operators, over-limit rows and filters on hidden fields.**
- [x] **Step 2: Implement catalog models, per-user/project field grants and explicit Pydantic semantic-query grammar.**
- [x] **Step 3: Implement policy planning with normalized parameters, read-only transaction, statement timeout, row/byte caps and immediate reauthorization; route plans above the synchronous threshold through audited Celery `QueryJob`.**
- [x] **Step 4: Implement deterministic mock, HTTP API, parameterized PostgreSQL, approved Superset dataset/chart and MinIO/file adapters; ClickHouse exposes the same read-only skeleton and safe unsupported response when unconfigured.**
- [x] **Step 5: Implement preview masking, watermark, no-store and audit. Hidden columns must be removed before serializer construction.**
- [x] **Step 6: Run catalog tests plus SQL-injection and permission-revocation integration tests; commit `feat: add governed natural language data queries`.**

### Task 8: Export Gateway, approvals and one-time downloads

**Files:**
- Create: `services/workspace_web/apps/exports/models.py`, `policy.py`, `services.py`, `tasks.py`, `serializers.py`, `views.py`
- Create: `packages/fbm_common/src/fbm_common/export_safety.py`
- Test: `services/workspace_web/tests/exports/test_policy.py`, `test_approval_race.py`, `test_download_grant.py`
- Test: `packages/fbm_common/tests/test_export_safety.py`

**Interfaces:**
- Produces: `decide_export(actor, request) -> ExportDecision`
- Produces: `approve_export(owner, request_id, version, constraints) -> ExportApproval`
- Produces: `consume_download_grant(actor, token) -> ExportArtifact`

```python
def decide_export(actor: User, request: ExportCommand) -> ExportDecision: ...
def approve_export(owner: User, request_id: UUID, version: int, constraints: ApprovalConstraints) -> ExportApproval: ...
def consume_download_grant(actor: User, token: str) -> ExportArtifact: ...
```

- [x] **Step 1: Write failing formula-injection tests covering `=`, `+`, `-`, `@`, tab and carriage-return prefixes for CSV/XLSX cells.**
- [x] **Step 2: Write failing policy, approval-race, foreign-export, expired/reused grant and blocked-user tests.**
- [x] **Step 3: Implement policy decisions, hourly/daily/concurrency/row/byte limits and transactional owner approval with `select_for_update` plus version check.**
- [x] **Step 4: Implement Celery artifact generation for CSV/XLSX/JSONL/ZIP, visible manifest metadata, checksum and private MinIO object.**
- [x] **Step 5: Implement random hashed DownloadGrant and atomic application-proxied streaming with immediate authorization and one-use semantics.**
- [x] **Step 6: Run export tests and worker integration; commit `feat: add controlled export gateway`.**

### Task 9: OAuth-protected MCP Gateway and Codex workflows

**Files:**
- Create: `services/workspace_web/apps/oauth/models.py`, `provider.py`, `views.py`
- Create: `services/mcp_gateway/app/main.py`, `auth.py`, `client.py`, `tool_guard.py`, `tools/read.py`, `tools/write.py`, `tools/owner.py`
- Create: `examples/codex/team-config.toml.example`, `examples/codex/owner-config.toml.example`
- Test: `services/mcp_gateway/tests/test_auth.py`, `test_tool_permissions.py`, `test_tool_audit.py`, `test_response_leakage.py`

**Interfaces:**
- Produces OAuth metadata, authorize, token, revoke and introspection endpoints.
- Produces MCP tools named in the design, including semantic dataset query and `fbm_get_product_cost_summary`.

```python
class FbmTokenVerifier(TokenVerifier):
    async def verify_token(self, token: str) -> AccessToken | None: ...

async def fbm_query_dataset(query: SemanticQuery, ctx: Context) -> QueryResult: ...
async def fbm_get_product_cost_summary(product_id: UUID, period: date, ctx: Context) -> TeamCostSummary: ...
```

- [ ] **Step 1: Write failing OAuth tests for PKCE, redirect allowlist, opaque token hashing, refresh rotation/reuse detection, scopes, expiry and immediate revocation.**
- [ ] **Step 2: Implement the authorization server, user-facing MCP connection/token management page and revocation flow in Django, plus MCP SDK 2.x resource-server verifier with RFC 9728 metadata and strict Origin validation.**
- [ ] **Step 3: Implement typed internal API client and central tool guard for scope, object permission, input/response size, correlation ID and safe errors.**
- [ ] **Step 4: Implement read/write/owner tool allowlists. Every write requires idempotency key and audit; no finance details, export bytes, SQL, shell or filesystem tools exist.**
- [ ] **Step 5: Add response-canary tests proving salaries/rates are absent from schemas, tool results, logs and exceptions, including OWNER MCP.**
- [ ] **Step 6: Validate with MCP Inspector and Codex OAuth login, run integration tests, and commit `feat: expose personal permission aware mcp tools`.**

### Task 10: Backup, operational hardening, documentation and acceptance

**Files:**
- Create: `infra/backup/backup.sh`, `restore.sh`, `verify-restore.sh`, `retention.sh`
- Create: `scripts/update.sh`, `scripts/rollback.sh`, `scripts/check-secrets.sh`
- Create: `docs/architecture.md`, `docs/threat-model.md`, `docs/rbac-matrix.md`, `docs/data-classification.md`, `docs/finance-engine.md`, `docs/export-policy.md`, `docs/audit.md`
- Create: `docs/codex-mcp-setup.md`, `docs/deployment.md`, `docs/server-hardening.md`, `docs/backup-and-restore.md`, `docs/incident-response.md`, `docs/admin-runbook.md`, `docs/user-guide.md`, `docs/acceptance-test.md`
- Create: `docs/openapi/workspace.json`, `docs/openapi/finance.json`, `docs/openapi/mcp-tools.json`, `docs/er-diagram.md`
- Create: `tests/e2e/test_acceptance.py`, `tests/integration/test_restore.py`
- Modify: `README.md`, `AGENTS.md`, `compose.yaml`, `infra/caddy/Caddyfile`

**Interfaces:**
- Produces operator commands: `backup`, `restore`, `verify-restore`, `update`, `rollback`
- Produces acceptance report: `docs/test-report.md`

```bash
./infra/backup/backup.sh --env-file /etc/fbm/production.env
./infra/backup/restore.sh --target-compose-project fbm_restore_test --backup-id latest
./infra/backup/verify-restore.sh --target-compose-project fbm_restore_test
```

- [ ] **Step 1: Write failing backup/restore integration test using synthetic PostgreSQL/MinIO data and audit checkpoint.**
- [ ] **Step 2: Implement encrypted restic backup with PostgreSQL dump, MinIO mirror, sanitized config inventory, checksums and GFS retention; never print repository password or key.**
- [ ] **Step 3: Implement restore into an isolated test Compose project and verify counts, object checksums, DB privileges and audit chain.**
- [ ] **Step 4: Add Caddy/Django production hardening, log rotation, healthchecks, disk/backup status and generic error pages.**
- [ ] **Step 5: Write architecture, threat model, RBAC matrix, classification, finance, export, audit, MCP, deployment, hardening, backup, incident, admin, user and acceptance documentation with exact commands.**
- [ ] **Step 6: Run the 30 acceptance criteria and all 25 mandatory security tests through pytest/Playwright; record exact command outputs in `docs/test-report.md`.**
- [ ] **Step 7: Run `ruff`, `mypy`, Django checks, Bandit, pip-audit, secret scan, Compose validation, unit/integration/e2e and restore verification; fix every failure.**
- [ ] **Step 8: Confirm no unresolved markers or real secrets, inspect `git status`, and commit `docs: finalize secure deployment and acceptance evidence`.**

## Execution order and checkpoints

Execute Tasks 1–10 in order. A task may consume only interfaces listed as produced by earlier tasks. After each task, record the passing command output in the commit message body or `docs/test-report.md`; do not begin the next task with a failing gate. If a dependency version or official protocol changed, pin the current supported stable version, update this plan and record the reason in `docs/assumptions.md` before changing code.
