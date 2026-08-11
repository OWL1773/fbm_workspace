from __future__ import annotations

from uuid import uuid4

import pytest


class FakeInternalClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def execute(self, **kwargs):
        self.calls.append(kwargs)
        return {"ok": True, "correlation_id": str(kwargs["correlation_id"])}


@pytest.mark.asyncio
async def test_central_guard_enforces_scope_and_write_idempotency() -> None:
    from services.mcp_gateway.app.tool_guard import ActorContext, ToolDenied, ToolGuard

    client = FakeInternalClient()
    guard = ToolGuard(client=client)
    actor = ActorContext(user_id=uuid4(), client_id="codex", scopes=frozenset({"mcp:read"}))

    await guard.invoke("fbm_list_projects", actor=actor, arguments={})
    await guard.invoke("fbm_search_contracts", actor=actor, arguments={"query": "договор"})
    with pytest.raises(ToolDenied, match="Недостаточно прав"):
        await guard.invoke(
            "fbm_create_task",
            actor=actor,
            arguments={"project_id": str(uuid4()), "title": "Test", "idempotency_key": "x" * 24},
        )

    writer = ActorContext(
        user_id=actor.user_id,
        client_id="codex",
        scopes=frozenset({"mcp:read", "mcp:write"}),
    )
    with pytest.raises(ToolDenied, match="idempotency"):
        await guard.invoke(
            "fbm_create_task",
            actor=writer,
            arguments={"project_id": str(uuid4()), "title": "Test", "idempotency_key": "short"},
        )


@pytest.mark.asyncio
async def test_owner_scope_does_not_exist_for_non_owner_tokens() -> None:
    from services.mcp_gateway.app.tool_guard import ActorContext, ToolDenied, ToolGuard

    guard = ToolGuard(client=FakeInternalClient())
    actor = ActorContext(
        user_id=uuid4(), client_id="codex", scopes=frozenset({"mcp:read", "mcp:write"})
    )
    with pytest.raises(ToolDenied):
        await guard.invoke(
            "fbm_set_emergency_lock",
            actor=actor,
            arguments={"active": True, "reason": "test", "idempotency_key": "x" * 24},
        )
