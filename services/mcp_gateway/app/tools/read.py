from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from ..tool_guard import ToolGuard, current_actor


class SemanticFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str = Field(min_length=1, max_length=100)
    operator: Literal["eq", "neq", "in", "not_in", "gt", "gte", "lt", "lte", "contains"]
    value: str | int | float | bool | list[str | int | float | bool]


class SemanticOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str = Field(min_length=1, max_length=100)
    direction: Literal["asc", "desc"] = "asc"


READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)


def register_read_tools(server: MCPServer, guard: ToolGuard) -> None:
    @server.tool(
        name="fbm_list_projects",
        description="Показывает доступные текущему сотруднику проекты FBM.",
        annotations=READ_ONLY,
    )
    async def list_projects(
        status: Literal["ACTIVE", "PAUSED", "ARCHIVED"] | None = None,
    ) -> dict[str, Any]:
        return await guard.invoke(
            "fbm_list_projects", actor=current_actor(), arguments={"status": status}
        )

    @server.tool(
        name="fbm_get_project",
        description="Возвращает безопасную карточку доступного проекта.",
        annotations=READ_ONLY,
    )
    async def get_project(project_id: UUID) -> dict[str, Any]:
        return await guard.invoke(
            "fbm_get_project", actor=current_actor(), arguments={"project_id": project_id}
        )

    @server.tool(
        name="fbm_list_datasets",
        description="Показывает доступные наборы данных и разрешённые метрики и измерения.",
        annotations=READ_ONLY,
    )
    async def list_datasets() -> dict[str, Any]:
        return await guard.invoke("fbm_list_datasets", actor=current_actor(), arguments={})

    @server.tool(
        name="fbm_query_dataset",
        description=(
            "Выполняет управляемый семантический запрос по разрешённым полям набора данных."
        ),
        annotations=READ_ONLY,
    )
    async def query_dataset(
        dataset_id: UUID,
        metrics: Annotated[list[str], Field(max_length=12)],
        dimensions: Annotated[tuple[str, ...], Field(max_length=12)] = (),
        filters: Annotated[tuple[SemanticFilter, ...], Field(max_length=20)] = (),
        order_by: Annotated[tuple[SemanticOrder, ...], Field(max_length=5)] = (),
        limit: int = 100,
    ) -> dict[str, Any]:
        return await guard.invoke(
            "fbm_query_dataset",
            actor=current_actor(),
            arguments={
                "dataset_id": dataset_id,
                "metrics": metrics,
                "dimensions": dimensions,
                "filters": filters,
                "order_by": order_by,
                "limit": limit,
            },
        )

    @server.tool(
        name="fbm_get_product_cost_summary",
        description=(
            "Возвращает безопасный округлённый диапазон полной себестоимости продукта за месяц."
        ),
        annotations=READ_ONLY,
    )
    async def get_product_cost_summary(product_id: UUID, period: date) -> dict[str, Any]:
        return await guard.invoke(
            "fbm_get_product_cost_summary",
            actor=current_actor(),
            arguments={"product_id": product_id, "period": period.isoformat()},
        )

    @server.tool(
        name="fbm_get_export_status",
        description="Показывает состояние собственной заявки на выгрузку без содержимого файла.",
        annotations=READ_ONLY,
    )
    async def get_export_status(export_id: UUID) -> dict[str, Any]:
        return await guard.invoke(
            "fbm_get_export_status", actor=current_actor(), arguments={"export_id": export_id}
        )

    @server.tool(
        name="fbm_search_contracts",
        description=(
            "Ищет по доступным договорам и возвращает безопасные карточки с цитатами "
            "по страницам или листам источника."
        ),
        annotations=READ_ONLY,
    )
    async def search_contracts(
        query: Annotated[str, Field(min_length=1, max_length=500)],
        year: Annotated[int | None, Field(ge=1900, le=2200)] = None,
        document_kind: Literal[
            "CONTRACT",
            "ADDENDUM",
            "SPECIFICATION",
            "APPENDIX",
            "ESTIMATE",
            "PROPOSAL",
            "ACT",
            "OTHER",
        ]
        | None = None,
        contract_id: UUID | None = None,
        limit: Annotated[int, Field(ge=1, le=5)] = 5,
    ) -> dict[str, Any]:
        return await guard.invoke(
            "fbm_search_contracts",
            actor=current_actor(),
            arguments={
                "query": query,
                "year": year,
                "document_kind": document_kind,
                "contract_id": contract_id,
                "limit": limit,
            },
        )

    @server.tool(
        name="fbm_search_knowledge",
        description=(
            "Ищет по доступной базе знаний и возвращает безопасные фрагменты "
            "с разделами и строками источника."
        ),
        annotations=READ_ONLY,
    )
    async def search_knowledge(
        query: Annotated[str, Field(min_length=1, max_length=500)],
        project_id: UUID | None = None,
        limit: Annotated[int, Field(ge=1, le=5)] = 5,
    ) -> dict[str, Any]:
        return await guard.invoke(
            "fbm_search_knowledge",
            actor=current_actor(),
            arguments={"query": query, "project_id": project_id, "limit": limit},
        )
