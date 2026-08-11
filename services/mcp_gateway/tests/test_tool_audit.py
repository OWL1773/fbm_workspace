from __future__ import annotations

from uuid import uuid4

import pytest


class CapturingClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def execute(self, **kwargs):
        self.calls.append(kwargs)
        return {"task": {"id": str(uuid4()), "title": kwargs["arguments"]["title"]}}


@pytest.mark.asyncio
async def test_write_passes_actor_correlation_and_idempotency_to_workspace() -> None:
    from services.mcp_gateway.app.tool_guard import ActorContext, ToolGuard

    client = CapturingClient()
    guard = ToolGuard(client=client)
    actor = ActorContext(
        user_id=uuid4(),
        client_id="codex-personal",
        scopes=frozenset({"mcp:read", "mcp:write"}),
    )
    key = "task-2026-08-11-000001"
    result = await guard.invoke(
        "fbm_create_task",
        actor=actor,
        arguments={"project_id": str(uuid4()), "title": "Сверить каналы", "idempotency_key": key},
    )

    assert result["task"]["title"] == "Сверить каналы"
    call = client.calls[0]
    assert call["actor_id"] == actor.user_id
    assert call["client_id"] == "codex-personal"
    assert call["idempotency_key"] == key
    assert call["correlation_id"]
