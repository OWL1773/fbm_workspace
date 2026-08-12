from __future__ import annotations

import time

import httpx
import pytest


@pytest.mark.asyncio
async def test_verifier_uses_internal_introspection_and_resource_binding() -> None:
    from services.mcp_gateway.app.auth import FbmTokenVerifier

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer service-secret"
        assert request.headers["X-Forwarded-Proto"] == "https"
        assert b"raw-access-token" in request.content
        return httpx.Response(
            200,
            json={
                "active": True,
                "client_id": "codex-client",
                "scope": "mcp:read mcp:write",
                "exp": int(time.time()) + 600,
                "sub": "10000000-0000-0000-0000-000000000001",
                "resource": "https://fbm.internal/mcp",
            },
        )

    verifier = FbmTokenVerifier(
        introspection_url="http://workspace/internal/v1/oauth/introspect/",
        service_token="service-secret",
        resource="https://fbm.internal/mcp",
        transport=httpx.MockTransport(handler),
    )
    access = await verifier.verify_token("raw-access-token")
    assert access is not None
    assert access.subject == "10000000-0000-0000-0000-000000000001"
    assert access.scopes == ["mcp:read", "mcp:write"]


def test_server_exposes_rfc9728_metadata_and_rejects_untrusted_origin() -> None:
    from starlette.testclient import TestClient

    from services.mcp_gateway.app.main import create_app

    app = create_app(service_token="test-secret", public_origin="https://fbm.internal")
    with TestClient(app) as client:
        metadata = client.get("/.well-known/oauth-protected-resource/mcp")
        assert metadata.status_code == 200
        assert metadata.json()["authorization_servers"] == ["https://fbm.internal"]

        rejected = client.post(
            "/mcp",
            headers={"Origin": "https://attacker.test"},
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )
        assert rejected.status_code == 403


def test_authenticated_streamable_http_initializes_and_lists_only_allowlisted_tools(
    monkeypatch,
) -> None:
    from mcp.server.auth.provider import AccessToken
    from starlette.testclient import TestClient

    from services.mcp_gateway.app.auth import FbmTokenVerifier
    from services.mcp_gateway.app.main import create_app

    async def verified(self, token: str):
        del self
        return AccessToken(
            token=token,
            client_id="codex-test",
            scopes=["mcp:read", "mcp:write"],
            subject="10000000-0000-0000-0000-000000000001",
            resource="https://fbm.internal/mcp",
        )

    monkeypatch.setattr(FbmTokenVerifier, "verify_token", verified)
    app = create_app(service_token="test-secret", public_origin="https://fbm.internal")
    headers = {
        "Authorization": "Bearer personal-token",
        "Origin": "https://fbm.internal",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-11-25",
    }
    with TestClient(app) as client:
        unauthorized = client.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 0, "method": "tools/list", "params": {}},
        )
        assert unauthorized.status_code == 401
        assert "resource_metadata=" in unauthorized.headers["WWW-Authenticate"]

        initialized = client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "Codex test", "version": "1"},
                },
            },
        )
        assert initialized.status_code == 200
        assert initialized.json()["result"]["serverInfo"]["name"] == "fbm-workspace"

        listed = client.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        names = {tool["name"] for tool in listed.json()["result"]["tools"]}
        assert names == {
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


@pytest.mark.asyncio
async def test_internal_client_marks_request_as_forwarded_https() -> None:
    from uuid import uuid4

    from services.mcp_gateway.app.client import WorkspaceInternalClient

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Forwarded-Proto"] == "https"
        return httpx.Response(200, json={"results": []})

    client = WorkspaceInternalClient(
        base_url="http://workspace-web:8000/internal/v1",
        service_token="service-secret",
        transport=httpx.MockTransport(handler),
    )
    result = await client.execute(
        tool_name="fbm_search_contracts",
        actor_id=uuid4(),
        client_id="codex-test",
        correlation_id=uuid4(),
        arguments={"query": "договор"},
        idempotency_key="",
    )

    assert result == {"results": []}
