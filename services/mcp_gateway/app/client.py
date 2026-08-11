from __future__ import annotations

from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import httpx


class InternalApiError(RuntimeError):
    """An intentionally opaque internal API failure."""


class WorkspaceInternalClient:
    def __init__(
        self,
        *,
        base_url: str,
        service_token: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        parsed = urlparse(base_url)
        allowed_hosts = {"workspace-web", "127.0.0.1", "localhost"}
        if parsed.scheme != "http" or parsed.hostname not in allowed_hosts:
            raise ValueError("workspace internal URL must stay on the private service network")
        self._url = f"{base_url.rstrip('/')}/mcp/execute/"
        self._service_token = service_token
        self._transport = transport

    async def execute(
        self,
        *,
        tool_name: str,
        actor_id: UUID,
        client_id: str,
        correlation_id: UUID,
        arguments: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=httpx.Timeout(55.0),
                follow_redirects=False,
                limits=httpx.Limits(max_connections=30, max_keepalive_connections=15),
            ) as client:
                response = await client.post(
                    self._url,
                    headers={
                        "Authorization": f"Bearer {self._service_token}",
                        "X-FBM-Actor-ID": str(actor_id),
                        "X-FBM-Client-ID": client_id,
                        "X-Correlation-ID": str(correlation_id),
                        "X-Forwarded-Proto": "https",
                    },
                    json={
                        "tool": tool_name,
                        "arguments": arguments,
                        "idempotency_key": idempotency_key,
                    },
                )
            if response.status_code != 200:
                raise InternalApiError("workspace request failed")
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise InternalApiError("workspace request failed") from exc
        if not isinstance(payload, dict):
            raise InternalApiError("workspace response failed validation")
        return payload
