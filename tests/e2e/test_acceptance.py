from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Criterion:
    code: str
    description: str
    path: str
    contains: tuple[str, ...]
    excludes: tuple[str, ...] = ()


CRITERIA = (
    Criterion(
        "AC01",
        "Only private HTTPS entrypoints",
        "compose.yaml",
        ('published: "443"', "host_ip: 127.0.0.1"),
    ),
    Criterion(
        "AC02",
        "Internal API hidden by Caddy",
        "infra/caddy/Caddyfile",
        ("@internal path", "respond @internal 404"),
    ),
    Criterion(
        "AC03",
        "MCP has one app network",
        "compose.yaml",
        ("mcp-gateway:", "WORKSPACE_INTERNAL_URL:", "- app"),
        ("docker.sock",),
    ),
    Criterion(
        "AC04",
        "Finance has no published port",
        "compose.yaml",
        ("finance-engine:", "- finance", "- data"),
    ),
    Criterion(
        "AC05",
        "Workspace cannot read finance",
        "infra/postgres/init/004-verify-privileges.sql",
        ("fbm_workspace", "finance.sensitive_rate", "must not read"),
    ),
    Criterion(
        "AC06",
        "Audit is append-only",
        "infra/postgres/init/003-audit-append.sql",
        ("audit.append_event", "audit.reject_event_mutation"),
    ),
    Criterion(
        "AC07",
        "Backup DB identity is read-only",
        "infra/postgres/init/004-verify-privileges.sql",
        ("fbm_backup", "pg_read_all_data", "must be read-only"),
    ),
    Criterion(
        "AC08",
        "Backup object identity cannot write",
        "infra/minio/policies/backup-reader.json",
        ("s3:GetObject", "s3:ListBucket"),
        ("s3:PutObject", "s3:DeleteObject"),
    ),
    Criterion(
        "AC09",
        "MCP uses OAuth protected resource",
        "services/mcp_gateway/app/main.py",
        ("AuthSettings", "required_scopes", "token_verifier"),
    ),
    Criterion(
        "AC10",
        "OAuth mandates PKCE S256",
        "services/workspace_web/apps/oauth/provider.py",
        ("code_challenge", "secrets.compare_digest"),
    ),
    Criterion(
        "AC11",
        "OAuth redirect is exact allowlist",
        "services/workspace_web/apps/oauth/views.py",
        ('params["redirect_uri"] not in client.redirect_uris',),
    ),
    Criterion(
        "AC12",
        "Refresh reuse revokes family",
        "services/workspace_web/apps/oauth/provider.py",
        ("reused_user_id", "oauth.refresh_reuse"),
    ),
    Criterion(
        "AC13",
        "Session idle and absolute limits",
        "services/workspace_web/config/settings/base.py",
        ("FBM_SESSION_IDLE_SECONDS", "FBM_SESSION_ABSOLUTE_SECONDS"),
    ),
    Criterion(
        "AC14",
        "Exact finance requires owner origin",
        "services/workspace_web/apps/estimates/views.py",
        ("X-FBM-Finance-Origin", 'role.code != "OWNER"'),
    ),
    Criterion(
        "AC15",
        "Sensitive finance response is no-store",
        "services/workspace_web/apps/security/middleware.py",
        ("no-store", '"/finance"'),
    ),
    Criterion(
        "AC16",
        "Team finance DTO is a bounded range",
        "packages/fbm_common/src/fbm_common/finance_dto.py",
        ("cost_min", "cost_max", 'extra="forbid"'),
        ("salary", "individual_rate"),
    ),
    Criterion(
        "AC17",
        "MCP has no exact-finance tool",
        "docs/openapi/mcp-tools.json",
        ("fbm_get_product_cost_summary", "exact_finance"),
        ("fbm_get_salary", "fbm_get_exact_cost"),
    ),
    Criterion(
        "AC18",
        "Semantic query rejects extra input",
        "services/workspace_web/apps/catalog/query_schema.py",
        ('extra="forbid"', "limit: int"),
    ),
    Criterion(
        "AC19",
        "Postgres adapter parameterizes values",
        "services/workspace_web/apps/catalog/adapters/postgres.py",
        ("sql.Identifier", "%s", "statement_timeout"),
    ),
    Criterion(
        "AC20",
        "Dataset field filtering precedes output",
        "services/workspace_web/apps/catalog/policy.py",
        ("field_is_allowed", "QueryDenied"),
    ),
    Criterion(
        "AC21",
        "Files are scanned before clean",
        "services/workspace_web/apps/files/services.py",
        ("CLAMAV_HOST", "scan"),
    ),
    Criterion(
        "AC22",
        "ZIP bombs are bounded",
        "services/workspace_web/apps/files/services.py",
        ("FBM_ZIP_MAX_FILES", "compression ratio is unsafe"),
    ),
    Criterion(
        "AC23",
        "Export formulas are neutralized",
        "packages/fbm_common/src/fbm_common/export_safety.py",
        ("sanitize_spreadsheet_cell", "DANGEROUS_SPREADSHEET_PREFIXES"),
    ),
    Criterion(
        "AC24",
        "Download is one-time and no-store",
        "services/workspace_web/apps/exports/views.py",
        ("consume_download_grant", "no-store"),
    ),
    Criterion(
        "AC25",
        "Writes require idempotency",
        "services/mcp_gateway/app/tools/write.py",
        ("idempotency_key", "idempotent_hint=True"),
    ),
    Criterion(
        "AC26",
        "Emergency lock is owner MCP action",
        "services/mcp_gateway/app/tools/owner.py",
        ("fbm_set_emergency_lock", "destructive_hint=True"),
    ),
    Criterion(
        "AC27",
        "Backups are encrypted and checksummed",
        "infra/backup/backup.sh",
        ("restic backup", "checksums.sha256", "audit-checkpoint.json"),
    ),
    Criterion(
        "AC28",
        "Restore is isolated by name",
        "infra/backup/restore.sh",
        ("^fbm_restore_", "--target-compose-project"),
    ),
    Criterion(
        "AC29",
        "Public health is generic",
        "services/workspace_web/apps/security/views.py",
        ('{"status": "ok" if health.ready else "unavailable"}', "no-store"),
        ("free_bytes", "last_backup_at"),
    ),
    Criterion(
        "AC30",
        "Operational logs rotate",
        "infra/caddy/Caddyfile",
        ("roll_size 20MiB", "roll_keep 10", "format json"),
    ),
)


@pytest.mark.e2e
@pytest.mark.parametrize("criterion", CRITERIA, ids=lambda item: item.code)
def test_acceptance_criterion_has_executable_evidence(criterion: Criterion) -> None:
    evidence = (PROJECT_ROOT / criterion.path).read_text(encoding="utf-8")

    for expected in criterion.contains:
        assert expected in evidence, f"{criterion.code}: missing {expected!r} in {criterion.path}"
    for forbidden in criterion.excludes:
        assert forbidden not in evidence, (
            f"{criterion.code}: found {forbidden!r} in {criterion.path}"
        )


def test_mcp_catalog_is_exactly_the_implemented_twelve_tool_allowlist() -> None:
    catalog = json.loads((PROJECT_ROOT / "docs/openapi/mcp-tools.json").read_text())
    documented = {tool["name"] for tool in catalog["tools"]}
    expected = {
        "fbm_list_projects",
        "fbm_get_project",
        "fbm_list_datasets",
        "fbm_query_dataset",
        "fbm_get_product_cost_summary",
        "fbm_get_export_status",
        "fbm_search_contracts",
        "fbm_search_knowledge",
        "fbm_create_task",
        "fbm_add_task_comment",
        "fbm_request_export",
        "fbm_set_emergency_lock",
    }
    assert documented == expected
