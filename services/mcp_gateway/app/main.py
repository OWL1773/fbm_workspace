from __future__ import annotations

import os
from urllib.parse import urlparse

import uvicorn
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .auth import token_verifier_from_environment
from .client import WorkspaceInternalClient
from .tool_guard import ToolGuard
from .tools import register_owner_tools, register_read_tools, register_write_tools

INSTRUCTIONS = (
    "Используй только семантические инструменты FBM. Никогда не проси и не пытайся получить "
    "зарплаты, персональные ставки или точные финансовые детали: MCP их не предоставляет. "
    "Для вопросов о себестоимости используй fbm_get_product_cost_summary; он возвращает только "
    "безопасный округлённый диапазон. Для вопросов по договорам используй "
    "fbm_search_contracts и опирайся на возвращённые страницы или листы. Для вопросов по "
    "внутренним правилам используй fbm_search_knowledge и указывай раздел и строки источника. "
    "Для изменений всегда создавай новый idempotency_key."
)


class StrictOriginMiddleware:
    def __init__(self, app: ASGIApp, *, allowed_origin: str) -> None:
        self._app = app
        self._allowed_origin = allowed_origin.rstrip("/")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            origin = Headers(scope=scope).get("origin")
            if origin is not None and origin.rstrip("/") != self._allowed_origin:
                response = JSONResponse({"error": "invalid_origin"}, status_code=403)
                await response(scope, receive, send)
                return
        await self._app(scope, receive, send)


def build_server(*, service_token: str, public_origin: str) -> MCPServer:
    origin = public_origin.rstrip("/")
    verifier = token_verifier_from_environment(
        public_origin=origin,
        service_token=service_token,
    )
    server = MCPServer(
        "fbm-workspace",
        title="FBM Workspace",
        description="Персональный доступ к проектам и управляемой аналитике FBM.",
        instructions=INSTRUCTIONS,
        version="0.1.0",
        token_verifier=verifier,
        auth=AuthSettings.model_validate(
            {
                "issuer_url": origin,
                "resource_server_url": f"{origin}/mcp",
                "required_scopes": ["mcp:read"],
            }
        ),
    )
    internal_url = os.environ.get("WORKSPACE_INTERNAL_URL", "http://workspace-web:8000/internal/v1")
    guard = ToolGuard(
        client=WorkspaceInternalClient(base_url=internal_url, service_token=service_token)
    )
    register_read_tools(server, guard)
    register_write_tools(server, guard)
    register_owner_tools(server, guard)

    @server.custom_route("/healthz", methods=["GET"])  # type: ignore[untyped-decorator]
    async def healthz(request: Request) -> JSONResponse:
        del request
        return JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})

    return server


def create_app(*, service_token: str, public_origin: str) -> ASGIApp:
    server = build_server(service_token=service_token, public_origin=public_origin)
    parsed = urlparse(public_origin)
    hostname = parsed.hostname or "fbm.internal"
    app = server.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        max_request_body_size=128 * 1024,
        host="0.0.0.0",  # noqa: S104  # nosec B104
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[
                hostname,
                f"{hostname}:*",
                "mcp-gateway:8002",
                "127.0.0.1:*",
                "localhost:*",
                "testserver",
            ],
            allowed_origins=[public_origin.rstrip("/")],
        ),
    )
    return StrictOriginMiddleware(app, allowed_origin=public_origin)


def app_from_environment() -> ASGIApp:
    public_origin = os.environ.get("FBM_PUBLIC_ORIGIN", "https://fbm.internal")
    from .auth import read_secret_file

    service_token = read_secret_file(
        os.environ.get("MCP_INTERNAL_TOKEN_FILE", "/run/secrets/mcp_internal_token")
    )
    return create_app(service_token=service_token, public_origin=public_origin)


if __name__ == "__main__":
    uvicorn.run(
        app_from_environment(),
        host="0.0.0.0",  # noqa: S104  # nosec B104
        port=8002,
        access_log=False,
    )
