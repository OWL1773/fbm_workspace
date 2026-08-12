from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from fbm_common.redaction import contains_personal_compensation
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

from .client import InternalApiError, WorkspaceInternalClient

MAX_INPUT_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 512 * 1024
FORBIDDEN_RESPONSE_MARKERS = (
    "salary",
    "compensation",
    "hourly_rate",
    "labor_cost",
    "resource_cost",
    "exact_cost",
    "download_token",
    "object_key",
    "presigned_url",
    "query_sql",
    "raw_sql",
    "rate-canary",
    "зарплат",
)


class ToolDenied(ToolError):
    pass


@dataclass(frozen=True, slots=True)
class ActorContext:
    user_id: UUID
    client_id: str
    scopes: frozenset[str]


@dataclass(frozen=True, slots=True)
class ToolPolicy:
    scope: str
    write: bool = False


TOOL_POLICIES: dict[str, ToolPolicy] = {
    "fbm_list_projects": ToolPolicy("mcp:read"),
    "fbm_get_project": ToolPolicy("mcp:read"),
    "fbm_list_datasets": ToolPolicy("mcp:read"),
    "fbm_query_dataset": ToolPolicy("mcp:read"),
    "fbm_get_product_cost_summary": ToolPolicy("mcp:read"),
    "fbm_get_export_status": ToolPolicy("mcp:read"),
    "fbm_search_contracts": ToolPolicy("mcp:read"),
    "fbm_search_knowledge": ToolPolicy("mcp:read"),
    "fbm_create_task": ToolPolicy("mcp:write", write=True),
    "fbm_add_task_comment": ToolPolicy("mcp:write", write=True),
    "fbm_request_export": ToolPolicy("mcp:write", write=True),
    "fbm_set_emergency_lock": ToolPolicy("mcp:owner", write=True),
}


def current_actor() -> ActorContext:
    access = get_access_token()
    if access is None or not access.subject:
        raise ToolDenied("Требуется персональная авторизация")
    try:
        user_id = UUID(access.subject)
    except ValueError as exc:
        raise ToolDenied("Требуется персональная авторизация") from exc
    return ActorContext(
        user_id=user_id,
        client_id=access.client_id,
        scopes=frozenset(access.scopes),
    )


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    return value


def _encoded(value: object) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ToolDenied("Некорректные данные запроса") from exc


def _response_is_safe(value: object) -> bool:
    serialized = _encoded(value).decode("utf-8").casefold()
    return not any(
        marker in serialized for marker in FORBIDDEN_RESPONSE_MARKERS
    ) and not contains_personal_compensation(serialized)


class ToolGuard:
    def __init__(self, *, client: WorkspaceInternalClient) -> None:
        self._client = client

    async def invoke(
        self, tool_name: str, *, actor: ActorContext, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        policy = TOOL_POLICIES.get(tool_name)
        if policy is None:
            raise ToolDenied("Инструмент недоступен")
        if policy.scope not in actor.scopes:
            raise ToolDenied("Недостаточно прав")
        plain_arguments = _plain(arguments)
        if (
            not isinstance(plain_arguments, dict)
            or len(_encoded(plain_arguments)) > MAX_INPUT_BYTES
        ):
            raise ToolDenied("Некорректные данные запроса")
        idempotency_key = str(plain_arguments.get("idempotency_key", ""))
        if policy.write and not 16 <= len(idempotency_key) <= 128:
            raise ToolDenied("Для изменения нужен idempotency key длиной 16–128 символов")
        if not policy.write and idempotency_key:
            raise ToolDenied("Некорректные данные запроса")
        correlation_id = uuid4()
        try:
            result = await self._client.execute(
                tool_name=tool_name,
                actor_id=actor.user_id,
                client_id=actor.client_id,
                correlation_id=correlation_id,
                arguments=plain_arguments,
                idempotency_key=idempotency_key,
            )
        except InternalApiError as exc:
            raise ToolDenied(f"Запрос не выполнен. Код: {correlation_id}") from exc
        if len(_encoded(result)) > MAX_RESPONSE_BYTES or not _response_is_safe(result):
            raise ToolDenied(f"Ответ остановлен политикой безопасности. Код: {correlation_id}")
        return result
