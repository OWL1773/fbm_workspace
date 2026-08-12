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


def test_internal_response_guard_distinguishes_legal_rate_from_personal_compensation() -> None:
    from apps.oauth.internal_api import _safe_response

    assert _safe_response({"snippet": "Процентная ставка НДС составляет 5%."})
    assert not _safe_response({"snippet": "Индивидуальная ставка сотрудника — 5000 руб."})
    assert not _safe_response({"snippet": "Оклад руководителя — 500000 руб."})


def test_contract_search_is_bounded_permission_aware_and_audited(
    client, roles, monkeypatch
) -> None:
    from apps.accounts.models import ProjectPermission, User
    from apps.contracts.models import Contract, ContractChunk, ContractDocument
    from apps.files.models import Attachment
    from apps.workspace.models import Client, Project, ProjectMember

    member = User.objects.create_user(email="mcp-contracts@example.test", role=roles["member"])
    project = Project.objects.create(
        client=Client.objects.create(name="Внутренние проекты", slug="mcp-contracts"),
        name="Договоры",
        code="MCP-CONTRACTS",
        created_by=member,
    )
    ProjectMember.objects.create(project=project, user=member)
    ProjectPermission.objects.create(
        project_id=project.id,
        user=member,
        permission=roles["permissions"]["project.view"],
    )
    contract = Contract.objects.create(
        project=project,
        family_key="MCP-1",
        title="Поддержка платформы",
        normalized_number="MCP-1",
        counterparty="ООО Тест",
        subject="Ежемесячная поддержка",
        key_terms={"payment_terms": "После акта"},
    )
    attachment = Attachment.objects.create(
        project=project,
        uploaded_by=member,
        original_name="contract-mcp-1.pdf",
        object_key="clean/mcp-contract-1",
        declared_mime="application/pdf",
        detected_mime="application/pdf",
        size_bytes=100,
        sha256="8" * 64,
        status=Attachment.Status.CLEAN,
    )
    document = ContractDocument.objects.create(
        project=project,
        contract=contract,
        attachment=attachment,
        title="Договор MCP-1",
        kind=ContractDocument.Kind.CONTRACT,
        sha256="8" * 64,
        extraction_method=ContractDocument.ExtractionMethod.TEXT,
        extraction_status=ContractDocument.ExtractionStatus.READY,
        locator_count=2,
    )
    ContractChunk.objects.create(
        document=document,
        locator_type=ContractChunk.LocatorType.PAGE,
        locator="3",
        ordinal=1,
        text="Ежемесячная поддержка включает мониторинг доступности.",
        text_sha256="9" * 64,
    )
    ContractChunk.objects.create(
        document=document,
        locator_type=ContractChunk.LocatorType.PAGE,
        locator="9",
        ordinal=2,
        text="SALARY-CANARY персональная зарплата",
        text_sha256="a" * 64,
        is_restricted=True,
        restricted_reason="PERSONAL_COMPENSATION",
    )
    events = []
    monkeypatch.setattr("apps.oauth.internal_api._record", events.append)

    response = _call(
        client,
        member.id,
        "fbm_search_contracts",
        {"query": "ежемесячная поддержка", "limit": 5},
    )

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store, max-age=0"
    assert len(response.json()["results"]) == 1
    result = response.json()["results"][0]
    assert set(result) == {
        "document_id",
        "contract_id",
        "title",
        "document_kind",
        "document_date",
        "contract_number",
        "counterparty",
        "subject",
        "status",
        "total_amount",
        "currency",
        "valid_from",
        "valid_until",
        "key_terms",
        "risks",
        "metadata",
        "snippets",
    }
    assert result["snippets"] == [
        {
            "source_name": "contract-mcp-1.pdf",
            "locator_type": "PAGE",
            "locator": "3",
            "text": "Ежемесячная поддержка включает мониторинг доступности.",
        }
    ]
    serialized = response.content.decode()
    assert "SALARY-CANARY" not in serialized
    assert "object_key" not in serialized
    assert len(events) == 1
    assert events[0].action == "mcp.tool.search_contracts"
    assert events[0].metadata["decision"] == "ALLOW"


def test_knowledge_search_returns_only_cited_safe_chunks(client, roles, monkeypatch) -> None:
    from apps.accounts.models import ProjectPermission, User
    from apps.files.models import Attachment
    from apps.knowledge.models import KnowledgeChunk, KnowledgeDocument
    from apps.workspace.models import Client, Project, ProjectMember

    member = User.objects.create_user(email="mcp-knowledge@example.test", role=roles["member"])
    project = Project.objects.create(
        client=Client.objects.create(name="Knowledge", slug="mcp-knowledge"),
        name="Analytics knowledge",
        code="MCP-KNOWLEDGE",
        created_by=member,
    )
    ProjectMember.objects.create(project=project, user=member)
    ProjectPermission.objects.create(
        project_id=project.id,
        user=member,
        permission=roles["permissions"]["project.view"],
    )
    attachment = Attachment.objects.create(
        project=project,
        uploaded_by=member,
        original_name="ru_language_gate_rules.md",
        object_key="clean/mcp-knowledge",
        declared_mime="text/plain",
        detected_mime="text/plain",
        size_bytes=500,
        sha256="b" * 64,
        status=Attachment.Status.CLEAN,
    )
    document = KnowledgeDocument.objects.create(
        project=project,
        attachment=attachment,
        document_key="ru-language-gate",
        title="Правила language gate",
        version="1.0",
        effective_date=date(2026, 7, 1),
        source_sha256="b" * 64,
    )
    KnowledgeChunk.objects.create(
        document=document,
        ordinal=1,
        heading_path="Правила / UTF-8",
        start_line=73,
        end_line=81,
        text="Для кириллицы используется lengthUTF8, а не length.",
        text_sha256="c" * 64,
    )
    KnowledgeChunk.objects.create(
        document=document,
        ordinal=2,
        heading_path="Restricted",
        start_line=82,
        end_line=83,
        text="SALARY-CANARY скрытый фрагмент",
        text_sha256="d" * 64,
        is_restricted=True,
        restricted_reason="PRIVATE",
    )
    events = []
    monkeypatch.setattr("apps.oauth.internal_api._record", events.append)

    response = _call(
        client,
        member.id,
        "fbm_search_knowledge",
        {"query": "lengthUTF8", "project_id": str(project.id), "limit": 5},
    )

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store, max-age=0"
    assert response.json()["results"] == [
        {
            "document_id": str(document.id),
            "title": "Правила language gate",
            "version": "1.0",
            "effective_date": "2026-07-01",
            "source_name": "ru_language_gate_rules.md",
            "heading_path": "Правила / UTF-8",
            "start_line": 73,
            "end_line": 81,
            "text": "Для кириллицы используется lengthUTF8, а не length.",
        }
    ]
    serialized = response.content.decode()
    assert "SALARY-CANARY" not in serialized
    assert "object_key" not in serialized
    assert len(events) == 1
    assert events[0].action == "mcp.tool.search_knowledge"
    assert events[0].metadata["decision"] == "ALLOW"


@pytest.mark.parametrize(
    "arguments",
    [
        {"query": "", "limit": 5},
        {"query": "договор", "limit": 6},
        {"query": "договор", "unknown": True},
    ],
)
def test_contract_search_rejects_unbounded_or_extra_input(
    client, channel_catalog, arguments
) -> None:
    response = _call(
        client,
        channel_catalog["member"].id,
        "fbm_search_contracts",
        arguments,
    )

    assert response.status_code == 400


def test_contract_search_denies_personal_compensation_query(client, channel_catalog) -> None:
    response = _call(
        client,
        channel_catalog["member"].id,
        "fbm_search_contracts",
        {"query": "какая зарплата у руководителя", "limit": 5},
    )

    assert response.status_code == 404
    assert response.json() == {"error": "Не найдено"}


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
