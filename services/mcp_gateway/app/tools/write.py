from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from ..tool_guard import ToolGuard, current_actor
from .read import SemanticFilter, SemanticOrder

WRITE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)


def register_write_tools(server: MCPServer, guard: ToolGuard) -> None:
    @server.tool(
        name="fbm_create_task",
        description="Создаёт задачу в доступном проекте. Повтор того же ключа безопасен.",
        annotations=WRITE,
    )
    async def create_task(
        project_id: UUID,
        title: Annotated[str, Field(min_length=1, max_length=240)],
        idempotency_key: Annotated[str, Field(min_length=16, max_length=128)],
        description: Annotated[str, Field(max_length=4000)] = "",
        priority: Literal["LOW", "NORMAL", "HIGH", "URGENT"] = "NORMAL",
        assignee_id: UUID | None = None,
    ) -> dict[str, Any]:
        return await guard.invoke(
            "fbm_create_task",
            actor=current_actor(),
            arguments={
                "project_id": project_id,
                "title": title,
                "description": description,
                "priority": priority,
                "assignee_id": assignee_id,
                "idempotency_key": idempotency_key,
            },
        )

    @server.tool(
        name="fbm_add_task_comment",
        description="Добавляет комментарий к доступной задаче. Повтор того же ключа безопасен.",
        annotations=WRITE,
    )
    async def add_task_comment(
        task_id: UUID,
        body: Annotated[str, Field(min_length=1, max_length=4000)],
        idempotency_key: Annotated[str, Field(min_length=16, max_length=128)],
    ) -> dict[str, Any]:
        return await guard.invoke(
            "fbm_add_task_comment",
            actor=current_actor(),
            arguments={
                "task_id": task_id,
                "body": body,
                "idempotency_key": idempotency_key,
            },
        )

    @server.tool(
        name="fbm_request_export",
        description="Создаёт контролируемую заявку на выгрузку результата семантического запроса.",
        annotations=WRITE,
    )
    async def request_export(
        dataset_id: UUID,
        metrics: Annotated[list[str], Field(max_length=12)],
        reason: Annotated[str, Field(min_length=3, max_length=500)],
        idempotency_key: Annotated[str, Field(min_length=16, max_length=128)],
        output_format: Literal["CSV", "XLSX", "JSONL"] = "CSV",
        dimensions: Annotated[tuple[str, ...], Field(max_length=12)] = (),
        filters: Annotated[tuple[SemanticFilter, ...], Field(max_length=20)] = (),
        order_by: Annotated[tuple[SemanticOrder, ...], Field(max_length=5)] = (),
        limit: int = 1000,
    ) -> dict[str, Any]:
        return await guard.invoke(
            "fbm_request_export",
            actor=current_actor(),
            arguments={
                "dataset_id": dataset_id,
                "metrics": metrics,
                "dimensions": dimensions,
                "filters": filters,
                "order_by": order_by,
                "limit": limit,
                "output_format": output_format,
                "reason": reason,
                "idempotency_key": idempotency_key,
            },
        )
