# Verification report — 2026-08-11

Scope: FBM Workspace MVP tasks 1–10, synthetic data only. Host: macOS/Colima; production target remains a dedicated Linux VM.

## Acceptance and behavior

```text
$ .venv/bin/pytest -q
169 passed, 18 skipped in 6.98s

$ .venv/bin/pytest -q tests/e2e/test_acceptance.py
31 passed in 0.02s

$ .venv/bin/pytest -q -m e2e tests/e2e/test_workspace_navigation.py
1 passed in 1.50s

$ ./scripts/run-security-tests.sh
25 passed in 1.50s
```

`test_acceptance.py` содержит 30 параметризованных `AC01…AC30` и отдельную проверку точного набора из 10 MCP tools, поэтому pytest показывает 31 test. Playwright реально выполнил login MEMBER и открыл разрешённый project.

## Live infrastructure integration

PostgreSQL 18 (workspace/finance/audit/readonly/backup roles):

```text
$ FBM_TEST_*_DATABASE_URL=<synthetic-local-urls> .venv/bin/pytest -q \
    tests/integration/test_database_privileges.py \
    tests/integration/test_finance_schema.py \
    tests/integration/test_finance_repository.py \
    tests/integration/test_catalog_postgres_adapter.py
13 passed in 0.36s
```

MinIO identities, включая новый backup reader:

```text
$ FBM_TEST_MINIO_*=<synthetic-local-values> .venv/bin/pytest -q \
    tests/integration/test_minio_privileges.py
4 passed in 0.16s
```

ClamAV был запущен отдельно при остановленных memory-heavy services:

```text
$ FBM_TEST_CLAMAV_HOST=127.0.0.1 FBM_TEST_CLAMAV_PORT=53310 \
    .venv/bin/pytest -q tests/integration/test_clamav_scan.py
1 passed in 0.13s
```

## Encrypted backup and isolated restore drill

На живых synthetic PostgreSQL 18 и MinIO создан restic snapshot, содержащий DB dump, два объекта, audit checkpoint, sanitized inventory и checksums. Snapshot восстановлен в новый Compose project `fbm_restore_task10b`; production/test-source volumes не использовались как target.

```text
backup completed: <synthetic-snapshot-id>
backup bundle integrity verified
restore completed in isolated project: fbm_restore_task10b
backup bundle integrity verified
isolated restore verified
```

После проверки target containers, networks, volumes, temporary repository/secrets и synthetic objects были удалены. Автотест tamper detection:

```text
$ .venv/bin/pytest -q tests/integration/test_restore.py
2 passed
```

## Static, security and dependency gates

```text
$ .venv/bin/ruff check .
All checks passed!

$ .venv/bin/mypy packages services
Success: no issues found in 162 source files

$ python manage.py check --deploy  # production settings + synthetic configuration
System check identified no issues (0 silenced).

$ .venv/bin/bandit -q -c pyproject.toml -r packages services
0 findings (narrow reviewed nosec annotations only)

$ .venv/bin/pip-audit
No known vulnerabilities found

$ ./scripts/check-secrets.sh
secret scan passed

$ docker compose --profile ops -f compose.yaml config --quiet
exit 0

$ caddy validate --config /etc/caddy/Caddyfile
Valid configuration

$ jq -e . docs/openapi/*.json && bash -n infra/backup/*.sh scripts/*.sh
exit 0
```

## Images

Fresh images built successfully: `fbm/workspace-web:task10`, `fbm/finance-engine:task10`, `fbm/mcp-gateway:task10`, `fbm/export-worker:task10`, `fbm/backup:task10`. Each reports `Config.User=fbm`. Backup image contains PostgreSQL 18.4 client, MinIO client and restic 0.18.1. MCP image has no `psql`, `mc` or `restic` executable.

## Skips accounting

The 18 skips in the default suite are environment-gated PostgreSQL, MinIO and ClamAV tests. They were all executed separately above against synthetic local services. No required acceptance or mandatory security test remains skipped.
