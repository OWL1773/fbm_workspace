from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from ..tool_guard import ToolGuard, current_actor


def register_owner_tools(server: MCPServer, guard: ToolGuard) -> None:
    @server.tool(
        name="fbm_set_emergency_lock",
        description="Включает или снимает аварийную блокировку рабочей области. Только владелец.",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def set_emergency_lock(
        active: bool,
        reason: Annotated[str, Field(min_length=3, max_length=500)],
        idempotency_key: Annotated[str, Field(min_length=16, max_length=128)],
    ) -> dict[str, Any]:
        return await guard.invoke(
            "fbm_set_emergency_lock",
            actor=current_actor(),
            arguments={
                "active": active,
                "reason": reason,
                "idempotency_key": idempotency_key,
            },
        )
