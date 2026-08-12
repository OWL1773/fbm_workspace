from __future__ import annotations

import json
from uuid import uuid4

import pytest

PRIVATE_CANARIES = ("SALARY-CANARY-111", "RATE-CANARY-222", "876543.21")


class LeakingClient:
    async def execute(self, **kwargs):
        del kwargs
        return {"result": {"salary": PRIVATE_CANARIES[0], "cost_min": "950000"}}


@pytest.mark.asyncio
async def test_guard_blocks_private_response_without_echoing_payload(caplog) -> None:
    from services.mcp_gateway.app.tool_guard import ActorContext, ToolDenied, ToolGuard

    guard = ToolGuard(client=LeakingClient())
    actor = ActorContext(
        user_id=uuid4(), client_id="codex", scopes=frozenset({"mcp:read", "mcp:owner"})
    )
    with pytest.raises(ToolDenied) as caught:
        await guard.invoke(
            "fbm_get_product_cost_summary",
            actor=actor,
            arguments={"product_id": str(uuid4()), "period": "2026-07-01"},
        )
    combined = str(caught.value) + caplog.text
    assert "безопасности" in str(caught.value)
    for canary in PRIVATE_CANARIES:
        assert canary not in combined


def test_response_guard_distinguishes_legal_rate_from_personal_compensation() -> None:
    from services.mcp_gateway.app.tool_guard import _response_is_safe

    assert _response_is_safe({"snippet": "Процентная ставка НДС составляет 5%."})
    assert not _response_is_safe({"snippet": "Персональная ставка сотрудника — 5000 руб."})
    assert not _response_is_safe({"snippet": "Зарплата руководителя — 500000 руб."})


def test_mcp_tool_names_and_schemas_have_no_raw_access_surface() -> None:
    from services.mcp_gateway.app.main import build_server

    server = build_server(service_token="test-secret", public_origin="https://fbm.internal")
    tools = server._tool_manager.list_tools()
    assert {tool.name for tool in tools} == {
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
    serialized = json.dumps(
        [
            {"name": tool.name, "description": tool.description, "schema": tool.parameters}
            for tool in tools
        ],
        ensure_ascii=False,
    ).casefold()
    for forbidden in (
        "salary",
        "ставк",
        "rate",
        "exact_cost",
        "sql",
        "shell",
        "filesystem",
        "download_token",
        "object_key",
    ):
        assert forbidden not in serialized
