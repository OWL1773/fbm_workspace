# Project Knowledge Base Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Добавить permission-aware базу проектных знаний и импортировать `ru_language_gate_rules.md` с поиском и цитатами через Codex MCP.

**Architecture:** Новый Django app `knowledge` хранит версионные документы и фрагменты по Markdown-разделам, а исходник остаётся private attachment после quarantine/ClamAV. Новый read-only MCP tool вызывает только permission-aware Django search и возвращает ограниченный DTO с заголовками и строками.

**Tech Stack:** Python 3.13, Django 5.2/PostgreSQL 18 full-text search, Pydantic 2, FastMCP, MinIO, ClamAV, pytest, Docker Compose.

## Global Constraints

- Production content and credentials must not enter Git, fixtures or logs.
- No generic SQL, filesystem, environment or raw-document MCP surface.
- Import accepts only regular non-symlink UTF-8 Markdown up to 2 MiB.
- Search is limited to current, MCP-visible, CLEAN documents in projects visible to the personal actor.
- Snippets are capped at 1 200 characters and results at five documents.
- Implementation runs inline because the environment forbids subagent delegation.

---

### Task 1: Markdown parser and knowledge persistence

**Files:**
- Create: `services/workspace_web/apps/knowledge/__init__.py`
- Create: `services/workspace_web/apps/knowledge/apps.py`
- Create: `services/workspace_web/apps/knowledge/models.py`
- Create: `services/workspace_web/apps/knowledge/parser.py`
- Create: `services/workspace_web/apps/knowledge/importer.py`
- Create: `services/workspace_web/apps/knowledge/migrations/0001_initial.py`
- Create: `services/workspace_web/tests/knowledge/test_import.py`
- Modify: `services/workspace_web/config/settings/base.py`

**Interfaces:**
- Consumes: `import_markdown_knowledge(source: Path, project: Project, actor: User, document_key: str, title: str, version: str, effective_date: date, store: ObjectStore | None, scanner: MalwareScanner | None, audit_sink: AuditSink | None) -> KnowledgeDocument`.
- Produces: immutable `KnowledgeDocument` versions and `KnowledgeChunk` line locators.

- [x] **Step 1: Write failing parser/import tests.** Cover nested headings, technical tokens, start/end lines, exact SHA idempotency, same-version mutation rejection and malware rejection using synthetic Markdown plus in-memory store/scanner.
- [x] **Step 2: Run `pytest services/workspace_web/tests/knowledge/test_import.py -q`.** Confirm import/module failures before implementation.
- [x] **Step 3: Implement the minimal parser.** Use heading stack for `#`–`######`, retain source lines, split oversized sections at blank-line boundaries, cap each chunk at 8 000 characters and compute SHA-256 over UTF-8 chunk text.
- [x] **Step 4: Implement models and migration.** Enforce unique `(project, document_key, version)`, unique `(document, ordinal)`, conditional one-current-version constraint, MCP visibility/restriction checks and indexes on project/key/current.
- [x] **Step 5: Implement transactional import.** Validate the path before reading, parse before upload, call `quarantine_upload`, synchronously call `scan_attachment`, publish only CLEAN content and preserve immutable version semantics.
- [x] **Step 6: Run the focused tests and `makemigrations --check --dry-run`.** Expected: tests pass and no uncommitted migration drift.

### Task 2: Permission-aware knowledge search

**Files:**
- Create: `services/workspace_web/apps/knowledge/services.py`
- Create: `services/workspace_web/tests/knowledge/test_search.py`

**Interfaces:**
- Consumes: `KnowledgeSearchQuery(query: str, project_id: UUID | None = None, limit: int = 5)`.
- Produces: `search_knowledge(actor: User, query: KnowledgeSearchQuery) -> list[KnowledgeSearchResult]`.

- [x] **Step 1: Write failing search tests.** A granted actor finds Russian text and `lengthUTF8`; another actor sees nothing; old versions and restricted chunks stay hidden; output has heading path and exact line range.
- [x] **Step 2: Run focused tests and confirm missing search implementation.**
- [x] **Step 3: Implement bounded search.** PostgreSQL combines Russian and simple vectors over chunk text/title/heading; SQLite fallback requires all normalized term prefixes; select only `projects_for(actor)`, current, visible, CLEAN and unrestricted rows.
- [x] **Step 4: Build a strict result DTO.** Return document id, title, version, effective date, source name, heading path, start/end lines and text capped to 1 200 characters.
- [x] **Step 5: Run all knowledge tests.**

### Task 3: Import command and MCP boundary

**Files:**
- Create: `services/workspace_web/apps/knowledge/management/__init__.py`
- Create: `services/workspace_web/apps/knowledge/management/commands/__init__.py`
- Create: `services/workspace_web/apps/knowledge/management/commands/import_markdown_knowledge.py`
- Create: `services/workspace_web/tests/knowledge/test_command.py`
- Modify: `services/workspace_web/apps/oauth/internal_api.py`
- Modify: `services/workspace_web/tests/oauth/test_internal_mcp.py`
- Modify: `services/mcp_gateway/app/main.py`
- Modify: `services/mcp_gateway/app/tool_guard.py`
- Modify: `services/mcp_gateway/app/tools/read.py`
- Modify: `services/mcp_gateway/tests/test_auth.py`
- Modify: `services/mcp_gateway/tests/test_response_leakage.py`

**Interfaces:**
- Consumes: command flags `path`, `--project-code`, `--actor`, `--document-key`, `--title`, `--document-version`, `--effective-date`; MCP arguments `query`, optional `project_id`, `limit`.
- Produces: `fbm_search_knowledge` under `mcp:read` with no idempotency key.

- [x] **Step 1: Write failing command and internal MCP tests.** Assert opaque error behavior, project isolation, exact response allowlist, no object key/local path and one audit decision.
- [x] **Step 2: Implement the management command.** Resolve actor/project, pass explicit typed metadata to importer and print only key/version/chunk count.
- [x] **Step 3: Implement internal Pydantic input and DTO dispatch.** Add tool to `SAFE_TOOL_NAMES`, call `search_knowledge`, serialize only defined fields and retain the existing output safety guard.
- [x] **Step 4: Implement gateway schema/tool.** Register `fbm_search_knowledge` as read-only/open-world false and add it to `TOOL_POLICIES` and server instructions.
- [x] **Step 5: Run workspace OAuth and gateway tests.**

### Task 4: Documentation, allowlist and full verification

**Files:**
- Modify: `docs/openapi/mcp-tools.json`
- Modify: `docs/codex-mcp-setup.md`
- Modify: `docs/admin-runbook.md`
- Modify: `docs/data-classification.md`
- Modify: `tests/e2e/test_acceptance.py`

**Interfaces:**
- Consumes: implemented twelfth MCP tool.
- Produces: synchronized operator/user documentation and exact allowlist.

- [x] **Step 1: Update the JSON schema/tool list from 11 to 12.** Include only `fbm_search_knowledge` as `mcp:read`, read-only, no idempotency.
- [x] **Step 2: Update runbooks.** Document mounted one-off import path, immutable versions, citations and examples for language-gate questions.
- [x] **Step 3: Run `pytest -q`, Ruff, mypy, compose config and secret scan.**
- [x] **Step 4: Commit the implementation.** Stage only knowledge-related files and synchronized docs/tests.

### Task 5: Production import and recoverability

**Files:**
- Read only: `/Users/codima/.codex/attachments/381dbacc-4257-4eeb-b1a2-1fdefa0f612b/ru_language_gate_rules.md`
- Write outside Git: encrypted backup repository and production PostgreSQL/MinIO through governed services.

**Interfaces:**
- Consumes: release image and the supplied Markdown mounted read-only for one command.
- Produces: current `ru-language-gate` version `1.0` in project `ANALYTICS`.

- [ ] **Step 1: Verify attachment SHA-256, UTF-8, line count, title/version/date and absence of secret patterns without printing full content.**
- [ ] **Step 2: Run the standard update workflow with a new immutable image tag.** It performs pre-rollout backup, migration, rollout and health checks.
- [ ] **Step 3: Import the document via a one-off read-only mount.** Run the command twice and verify stable document/attachment/chunk counts.
- [ ] **Step 4: Query through MCP path.** Test recall-first/rejected-only-by-admin, `lengthUTF8`, domain exact/suffix and QA/gold-set sections; do not print the entire source.
- [ ] **Step 5: Verify denial from an ungranted synthetic actor inside a rollback transaction.**
- [ ] **Step 6: Create a post-import encrypted backup, restore into `fbm_restore_knowledge_20260812`, run integrity/audit/privilege/MinIO verification, then remove only that isolated restore project and its temporary state.**
