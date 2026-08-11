from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fbm_common.finance_dto import TeamCostSummary, TeamEstimateResult

pytestmark = pytest.mark.django_db
pytest_plugins = ["services.workspace_web.tests.catalog.conftest"]


def _headers(user_id: UUID, *, client_id: str = "codex-test") -> dict[str, str]:
    return {
        "HTTP_AUTHORIZATION": "Bearer service-secret",
        "HTTP_X_FBM_ACTOR_ID": str(user_id),
        "HTTP_X_FBM_CLIENT_ID": client_id,
        "HTTP_X_CORRELATION_ID": str(uuid4()),
    }


@pytest.fixture(autouse=True)
def internal_secret(settings, tmp_path):
    secret_file = tmp_path / "mcp-internal"
    secret_file.write_text("service-secret")
    settings.MCP_INTERNAL_TOKEN_FILE = str(secret_file)


def _call(client, user_id: UUID, tool: str, arguments: dict[str, object], key: str = ""):
    return client.post(
        "/internal/v1/mcp/execute/",
        data=json.dumps({"tool": tool, "arguments": arguments, "idempotency_key": key}),
        content_type="application/json",
        **_headers(user_id),
    )


def test_semantic_channel_query_rechecks_dataset_grant_and_hides_private_fields(
    client, channel_catalog
) -> None:
    member = channel_catalog["member"]
    dataset = channel_catalog["dataset"]
    response = _call(
        client,
        member.id,
        "fbm_query_dataset",
        {
            "dataset_id": str(dataset.id),
            "metrics": ["channel_count"],
            "dimensions": [],
            "filters": [
                {"field": "platform", "operator": "eq", "value": "youtube"},
                {"field": "status", "operator": "eq", "value": "active"},
            ],
            "order_by": [],
            "limit": 100,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["rows"] == [{"channel_count": 2}]
    serialized = response.content.decode().casefold()
    assert "salary" not in serialized
    assert "canary" not in serialized

    member.is_active = False
    member.save(update_fields=("is_active",))
    assert _call(client, member.id, "fbm_list_datasets", {}).status_code == 404


def test_write_is_idempotent_and_audited_with_mcp_channel(client, roles, monkeypatch) -> None:
    from apps.accounts.models import ProjectPermission, User
    from apps.workspace.models import Client, Project, ProjectMember, Task

    admin = User.objects.create_user(email="mcp-admin@example.test", role=roles["admin"])
    project = Project.objects.create(
        client=Client.objects.create(name="MCP client", slug="mcp-client"),
        name="MCP project",
        code="MCP",
        created_by=admin,
    )
    ProjectMember.objects.create(project=project, user=admin)
    ProjectPermission.objects.create(
        user=admin, project_id=project.id, permission=roles["permissions"]["project.edit"]
    )
    events = []
    monkeypatch.setattr("apps.oauth.internal_api._record", events.append)
    key = "create-task-20260811-0001"
    arguments = {"project_id": str(project.id), "title": "Сверить каналы"}

    first = _call(client, admin.id, "fbm_create_task", arguments, key)
    second = _call(client, admin.id, "fbm_create_task", arguments, key)

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert Task.objects.count() == 1
    assert [event.actor_channel.value for event in events] == ["MCP", "MCP"]
    assert events[0].correlation_id
    assert events[1].metadata["decision"] == "REPLAY"

    mismatch = _call(
        client,
        admin.id,
        "fbm_create_task",
        {"project_id": str(project.id), "title": "Другая задача"},
        key,
    )
    assert mismatch.status_code == 409
    assert Task.objects.count() == 1


class SafeFinanceClient:
    def calculate_team(
        self, *, actor_user_id: UUID, product_id: UUID, period: date
    ) -> TeamEstimateResult:
        del actor_user_id
        return TeamEstimateResult(
            estimate_id=uuid4(),
            summary=TeamCostSummary(
                product_id=product_id,
                period=period,
                cost_min=Decimal("950000"),
                cost_max=Decimal("1050000"),
                policy_version=uuid4(),
            ),
        )


def test_owner_mcp_cost_result_is_still_safe_range_only(client, roles, monkeypatch) -> None:
    from apps.accounts.models import User
    from apps.estimates import services

    owner = User.objects.create_user(email="mcp-owner@example.test", role=roles["owner"])
    monkeypatch.setattr(services, "default_finance_client", lambda: SafeFinanceClient())
    response = _call(
        client,
        owner.id,
        "fbm_get_product_cost_summary",
        {"product_id": str(uuid4()), "period": "2026-07-01"},
    )

    assert response.status_code == 200
    assert set(response.json()) == {
        "id",
        "product_id",
        "period",
        "cost_min",
        "cost_max",
        "currency",
        "policy_version",
    }
    serialized = response.content.decode().casefold()
    for forbidden in ("salary", "rate", "exact", "labor", "resource_total"):
        assert forbidden not in serialized


def test_internal_endpoint_rejects_unknown_tools_and_missing_service_auth(
    client, channel_catalog
) -> None:
    member = channel_catalog["member"]
    missing = client.post(
        "/internal/v1/mcp/execute/",
        data=json.dumps({"tool": "fbm_list_projects", "arguments": {}}),
        content_type="application/json",
        HTTP_X_FBM_ACTOR_ID=str(member.id),
        HTTP_X_FBM_CLIENT_ID="codex-test",
        HTTP_X_CORRELATION_ID=str(uuid4()),
    )
    assert missing.status_code == 401
    assert _call(client, member.id, "fbm_run_shell", {}).status_code == 404
    assert _call(client, member.id, "fbm_query_dataset", {"sql": "select 1"}).status_code == 400


def test_internal_exception_is_generic_and_does_not_log_private_canary(
    client, channel_catalog, monkeypatch, caplog
) -> None:
    member = channel_catalog["member"]

    def fail(*args, **kwargs):
        del args, kwargs
        raise RuntimeError("SALARY-CANARY-SHOULD-NOT-ESCAPE")

    monkeypatch.setattr("apps.oauth.internal_api._dispatch", fail)
    response = _call(client, member.id, "fbm_list_projects", {})
    assert response.status_code == 500
    combined = response.content.decode() + caplog.text
    assert "SALARY-CANARY" not in combined
    assert response.json() == {"error": "Временно недоступно"}
