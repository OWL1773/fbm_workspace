# FBM Workspace agent rules

## Architecture boundaries

- `workspace-web` owns users, permissions, projects, catalog, exports and the web/API surface.
- `finance-engine` is the only service allowed to read raw finance tables or the finance master key.
- `mcp-gateway` calls permission-aware Django APIs only. It never connects to PostgreSQL, Redis, MinIO or Finance Engine.
- `export-worker` receives immutable export jobs and never decides authorization.
- Do not create a generic SQL, shell, environment or filesystem interface.

## Security invariants

- Authorize every request, object and serialized field on the backend.
- Unauthorized fields must be absent from JSON and HTML, not set to `null` or hidden with CSS.
- Never log passwords, tokens, TOTP secrets, salaries, individual rates, finance keys or confidential file contents.
- Route structured metadata through `fbm_common.redaction.redact_mapping`.
- All MCP and side-effecting API actions require a personal actor, correlation ID and audit event.
- Production credentials, data and backups must not enter the repository, tests, devcontainer or Codex context.
- Use standard cryptographic libraries and primitives only.

## Development workflow

- Use synthetic fixtures only.
- Write a failing test and observe the expected failure before production code.
- Django migrations are immutable after merge. Add a new migration for every schema change.
- Add authorization and negative tests for every endpoint, serializer, view and MCP tool.
- Keep public IDs as UUIDs and datetimes timezone-aware in UTC.
- Use explicit serializer/DTO field allowlists; never serialize models wholesale.
- Update affected documentation in the same change.

## Commands

```bash
uv sync --all-groups
uv run pytest
uv run ruff check .
uv run mypy packages services
uv run bandit -c pyproject.toml -r packages services
uv run pip-audit
docker compose config --quiet
```

Run the narrow test first, then the full relevant suite. Do not claim completion without fresh command output.

## Security-sensitive files

Changes under `services/finance_engine`, `infra/postgres`, `infra/backup`, authentication, authorization, audit, downloads or MCP auth require focused negative tests and review against `docs/security-invariants.md`. Never weaken a boundary to make a test pass.

