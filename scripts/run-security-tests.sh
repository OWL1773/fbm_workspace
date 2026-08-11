#!/usr/bin/env bash
set -Eeuo pipefail

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd -- "$PROJECT_ROOT"

if [[ -x "$PROJECT_ROOT/.venv/bin/pytest" ]]; then
  pytest_command=("$PROJECT_ROOT/.venv/bin/pytest")
elif command -v uv >/dev/null; then
  pytest_command=(uv run pytest)
else
  printf '%s\n' 'pytest environment is unavailable' >&2
  exit 1
fi

exec "${pytest_command[@]}" -q \
  services/workspace_web/tests/accounts/test_rbac.py::test_object_grant_cannot_exceed_role_ceiling \
  services/workspace_web/tests/workspace/test_project_access.py::test_html_project_detail_is_idor_safe \
  services/workspace_web/tests/accounts/test_sessions.py::test_server_session_is_bound_to_fingerprint_and_can_be_revoked \
  services/workspace_web/tests/accounts/test_sessions.py::test_idle_and_absolute_deadlines_are_enforced \
  services/workspace_web/tests/accounts/test_step_up.py::test_step_up_requires_owner_password_totp_and_matches_base_session \
  services/workspace_web/tests/estimates/test_owner_details.py::test_owner_detail_requires_local_origin_and_fresh_step_up \
  services/workspace_web/tests/estimates/test_finance_boundary.py::test_member_api_persists_and_returns_only_safe_finance_fields \
  services/workspace_web/tests/estimates/test_finance_boundary.py::test_differential_probe_creates_security_alert_without_leaking_reason \
  services/workspace_web/tests/audit/test_chain.py::test_audit_writer_redacts_sensitive_metadata_before_database \
  services/workspace_web/tests/audit/test_chain.py::test_audit_chain_verifier_detects_payload_tamper \
  services/workspace_web/tests/catalog/test_query_policy.py::test_schema_rejects_sql_shape_bad_operators_and_over_limit \
  services/workspace_web/tests/catalog/test_query_policy.py::test_policy_rejects_unknown_and_globally_hidden_fields \
  services/workspace_web/tests/catalog/test_query_policy.py::test_permission_revocation_applies_when_existing_plan_is_executed \
  services/workspace_web/tests/catalog/test_adapters.py::test_postgres_compiler_keeps_injection_value_out_of_statement \
  services/workspace_web/tests/files/test_uploads.py::test_traversal_mime_spoof_and_oversize_are_rejected \
  services/workspace_web/tests/files/test_uploads.py::test_zip_bomb_ratio_is_rejected \
  services/workspace_web/tests/files/test_uploads.py::test_quarantined_file_cannot_download_until_clean_scan \
  services/workspace_web/tests/exports/test_approval_race.py::test_owner_approval_is_versioned_and_cannot_be_replayed \
  services/workspace_web/tests/exports/test_download_grant.py::test_download_grant_is_random_hashed_and_single_use \
  services/workspace_web/tests/exports/test_worker.py::test_xlsx_and_zip_renderers_neutralize_formula_cells \
  services/workspace_web/tests/oauth/test_provider.py::test_pkce_code_exchange_stores_only_hashes_and_binds_resource \
  services/workspace_web/tests/oauth/test_provider.py::test_redirects_and_scopes_are_strictly_allowlisted \
  services/workspace_web/tests/oauth/test_provider.py::test_refresh_rotation_reuse_revokes_whole_family_and_alerts \
  services/workspace_web/tests/oauth/test_internal_mcp.py::test_owner_mcp_cost_result_is_still_safe_range_only \
  services/workspace_web/tests/oauth/test_internal_mcp.py::test_internal_endpoint_rejects_unknown_tools_and_missing_service_auth
