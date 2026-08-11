# Contract Knowledge Import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Load the complete 2024–2026 contract archive into a permission-aware local knowledge base with source-grounded Russian search in web and Codex.

**Architecture:** `workspace-web` owns contract families, immutable document records, source aliases and locator chunks. A host-only preparer emits a versioned manifest outside Git; an owner-run Django command validates and imports it through the existing quarantine/ClamAV/MinIO boundary. `mcp-gateway` exposes one bounded read-only search tool backed only by the permission-aware internal API.

**Tech Stack:** Python 3.13, Django 5.2, PostgreSQL 18 full-text search, SQLite test fallback, MinIO/S3, ClamAV, FastMCP, Poppler, LibreOffice, Tesseract, openpyxl.

## Global Constraints

- Production originals, extracted text and manifests never enter Git or synthetic tests.
- Every document lookup is restricted by `project.view` on the backend; unauthorized fields are absent.
- MCP never returns full files, object keys, download URLs, raw finance data, salary or individual-rate text.
- Every MCP call is personal, correlated and audited; errors never echo document content.
- The import is idempotent by `(project, sha256)` and preserves every source path as an alias.
- All production code follows observed RED → GREEN tests.

---

### Task 1: Secure office-document MIME detection

**Files:**
- Modify: `services/workspace_web/apps/files/services.py`
- Modify: `services/workspace_web/tests/files/test_uploads.py`

**Interfaces:**
- Consumes: `quarantine_upload(actor, upload, project, store=...) -> Attachment`.
- Produces: `_detect_mime(content: bytes) -> str` support for DOCX/XLSX and OLE DOC with structural checks.

- [ ] Write synthetic uploads proving valid DOCX/XLSX/DOC acceptance and renamed ZIP/OLE rejection.
- [ ] Run `uv run pytest services/workspace_web/tests/files/test_uploads.py -q` and confirm the new cases fail because office MIME types are not recognized.
- [ ] Detect OOXML from required ZIP members and legacy DOC from OLE magic plus Word stream names; keep generic ZIP validation unchanged.
- [ ] Re-run the narrow test and confirm it passes.
- [ ] Commit only MIME code and tests as `feat(files): validate contract office formats`.

### Task 2: Contract schema and permission-aware search service

**Files:**
- Create: `services/workspace_web/apps/contracts/__init__.py`
- Create: `services/workspace_web/apps/contracts/apps.py`
- Create: `services/workspace_web/apps/contracts/models.py`
- Create: `services/workspace_web/apps/contracts/services.py`
- Create: `services/workspace_web/apps/contracts/migrations/0001_initial.py`
- Create: `services/workspace_web/apps/contracts/migrations/__init__.py`
- Create: `services/workspace_web/tests/contracts/test_search.py`
- Modify: `services/workspace_web/config/settings/base.py`

**Interfaces:**
- Produces: `search_contracts(actor: User, query: ContractSearchQuery) -> list[ContractSearchResult]`.
- Produces: models `Contract`, `ContractDocument`, `ContractSourceAlias`, `ContractChunk`, `ContractImportRun`.

- [ ] Write model/service tests with synthetic contract text for ranking, locator citations, duplicate SHA rejection, restricted-chunk omission and outsider denial.
- [ ] Run the narrow test and confirm missing app/models/service failures.
- [ ] Add focused models, immutable constraints and the search DTO/service with PostgreSQL Russian FTS plus SQLite fallback.
- [ ] Create and inspect the migration; verify public UUIDs, indexes and constraints.
- [ ] Re-run contract tests and commit as `feat(contracts): add permission-aware knowledge index`.

### Task 3: Versioned manifest preparation and validation

**Files:**
- Create: `scripts/prepare-contract-import.py`
- Create: `services/workspace_web/apps/contracts/manifest.py`
- Create: `services/workspace_web/tests/contracts/test_manifest.py`
- Modify: `pyproject.toml`

**Interfaces:**
- Produces: `load_manifest(path: Path) -> ContractImportManifest` with Pydantic `extra="forbid"` and content hash verification.
- Produces: CLI `prepare-contract-import.py SOURCE_ZIP OUTPUT_DIR` emitting `contract-import-v1.json` and locator text files.

- [ ] Write synthetic archive tests for traversal rejection, nested archive limits, SHA deduplication, alias preservation, page/sheet locators and manifest tamper detection.
- [ ] Run the tests and confirm the preparer/manifest imports are missing.
- [ ] Implement the bounded preparer using explicit subprocess argument arrays for Poppler/LibreOffice/Tesseract and openpyxl read-only sheets; never invoke a shell.
- [ ] Implement strict manifest validation, relative-path resolution under one root and SHA-256 checks.
- [ ] Re-run tests and commit as `feat(contracts): prepare validated import manifests`.

### Task 4: Idempotent production importer

**Files:**
- Create: `services/workspace_web/apps/contracts/management/__init__.py`
- Create: `services/workspace_web/apps/contracts/management/commands/__init__.py`
- Create: `services/workspace_web/apps/contracts/management/commands/import_contract_manifest.py`
- Create: `services/workspace_web/tests/contracts/test_import_command.py`

**Interfaces:**
- Consumes: validated `ContractImportManifest`, `quarantine_upload`, `scan_attachment`.
- Produces: `manage.py import_contract_manifest MANIFEST --project-code CONTRACTS --actor EMAIL`.

- [ ] Write command tests proving clean import, rejected scan, rollback before publication, alias preservation and idempotent rerun.
- [ ] Run the narrow tests and confirm the command is unavailable.
- [ ] Implement project/actor resolution, Attachment ingestion, CLEAN enforcement and transactional upserts without logging content.
- [ ] Re-run tests and commit as `feat(contracts): import manifests through quarantine`.

### Task 5: Web contract browser

**Files:**
- Create: `services/workspace_web/apps/contracts/urls.py`
- Create: `services/workspace_web/apps/contracts/views.py`
- Create: `services/workspace_web/templates/contracts/index.html`
- Create: `services/workspace_web/templates/contracts/detail.html`
- Create: `services/workspace_web/tests/contracts/test_views.py`
- Modify: `services/workspace_web/config/urls.py`
- Modify: `services/workspace_web/templates/base.html`
- Modify: `services/workspace_web/static/src/input.css`

**Interfaces:**
- Consumes: `search_contracts` and existing authorized attachment download.
- Produces: `/contracts/` list/search and `/contracts/<uuid>/` detail pages.

- [ ] Write authenticated view tests proving visible cards/citations and generic 404 for outsiders.
- [ ] Run and observe missing routes.
- [ ] Implement bounded paginated views and allowlisted templates with no full raw text in list results.
- [ ] Rebuild CSS, re-run tests and commit as `feat(contracts): add protected contract browser`.

### Task 6: Bounded MCP contract search

**Files:**
- Modify: `services/workspace_web/apps/oauth/internal_api.py`
- Modify: `services/workspace_web/tests/oauth/test_internal_mcp.py`
- Modify: `services/mcp_gateway/app/tools/read.py`
- Modify: `services/mcp_gateway/app/main.py`
- Modify: `services/mcp_gateway/tests/test_response_leakage.py`
- Modify: `docs/openapi/mcp-tools.json`
- Modify: `tests/e2e/test_acceptance.py`

**Interfaces:**
- Produces: read-only `fbm_search_contracts(query, year=None, document_kind=None, contract_id=None, limit=5)`.
- Returns: allowlisted contract/document metadata and at most three 600-character source snippets per result.

- [ ] Write internal API and MCP tests for schema bounds, project authorization, restricted omission, audit, no-store response and absence of raw/download fields.
- [ ] Run both narrow suites and observe unknown-tool failures.
- [ ] Register the tool, strict Pydantic input and permission-aware dispatcher; update instructions and exact 11-tool allowlist.
- [ ] Re-run MCP/internal/e2e tests and commit as `feat(mcp): expose bounded contract search`.

### Task 7: Prepare and curate the real archive outside Git

**Files:**
- Runtime only: `/Users/codima/.local/share/fbm-production/imports/contracts-2024-2026-c0aecc37/`

**Interfaces:**
- Consumes: attached ZIP SHA-256 pinned in the design.
- Produces: validated manifest with 81 aliases, 58 unique documents and detailed structured cards.

- [ ] Install/check local Poppler, LibreOffice and Russian/English Tesseract without uploading source data.
- [ ] Run the preparer against the pinned archive and save all output under the private import root.
- [ ] Review extraction metrics without printing confidential text; OCR low-text documents and re-run validation.
- [ ] Curate document families, numbers, counterparties, dates, subject, sums, payment/acceptance, duties, liability, IP/confidentiality, termination and risks using source locators.
- [ ] Validate exact counts, hashes and locator coverage; keep a machine-readable QA report outside Git.

### Task 8: Deploy, import and verify local production

**Files:**
- Runtime only: production Compose project, PostgreSQL, MinIO and encrypted backup repository.

**Interfaces:**
- Consumes: built images, migration and validated real manifest.
- Produces: live protected `Договоры` project and searchable corpus for all three active users.

- [ ] Run full tests, Ruff, mypy, Bandit, secret scan and Compose validation with fresh output.
- [ ] Build updated images, run migration and health-check all services.
- [ ] Create or resolve the `Договоры` project, grant all active human users view access and run the importer as owner.
- [ ] Verify database/MinIO counts, hashes, aliases, source locators and zero quarantined/rejected imported documents.
- [ ] Execute live acceptance queries for number, counterparty, dates, amounts, terms, obligations and risks; verify an outsider receives no result.
- [ ] Run a production backup and restore verification, then report counts and local URLs without exposing contract contents.

