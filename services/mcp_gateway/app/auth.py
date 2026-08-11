from __future__ import annotations

import os

import httpx
from mcp.server.auth.provider import AccessToken, TokenVerifier
from pydantic import BaseModel, ConfigDict, ValidationError


class IntrospectionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active: bool
    client_id: str = ""
    scope: str = ""
    exp: int | None = None
    sub: str = ""
    resource: str = ""


def read_secret_file(path: str) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        raw = os.read(descriptor, 1025)
    finally:
        os.close(descriptor)
    if not raw or len(raw) > 1024:
        raise RuntimeError("service credential is unavailable")
    try:
        value = raw.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        raise RuntimeError("service credential is unavailable") from exc
    if not value:
        raise RuntimeError("service credential is unavailable")
    return value


class FbmTokenVerifier(TokenVerifier):
    def __init__(
        self,
        *,
        introspection_url: str,
        service_token: str,
        resource: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._introspection_url = introspection_url
        self._service_token = service_token
        self._resource = resource.rstrip("/")
        self._transport = transport

    async def verify_token(self, token: str) -> AccessToken | None:
        if not token or len(token) > 1024:
            return None
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=httpx.Timeout(3.0),
                follow_redirects=False,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            ) as client:
                response = await client.post(
                    self._introspection_url,
                    headers={
                        "Authorization": f"Bearer {self._service_token}",
                        "X-Forwarded-Proto": "https",
                    },
                    data={"token": token},
                )
            if response.status_code != 200:
                return None
            result = IntrospectionResult.model_validate(response.json())
        except (httpx.HTTPError, ValueError, ValidationError):
            return None
        if (
            not result.active
            or not result.client_id
            or not result.sub
            or result.resource.rstrip("/") != self._resource
        ):
            return None
        scopes = [scope for scope in result.scope.split() if scope]
        return AccessToken(
            token=token,
            client_id=result.client_id,
            scopes=scopes,
            expires_at=result.exp,
            resource=self._resource,
            subject=result.sub,
            claims={"resource": self._resource},
        )


def token_verifier_from_environment(
    *,
    public_origin: str,
    service_token: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FbmTokenVerifier:
    internal_base = os.environ.get(
        "WORKSPACE_INTERNAL_URL", "http://workspace-web:8000/internal/v1"
    )
    resolved_token = service_token or read_secret_file(
        os.environ.get("MCP_INTERNAL_TOKEN_FILE", "/run/secrets/mcp_internal_token")
    )
    return FbmTokenVerifier(
        introspection_url=f"{internal_base.rstrip('/')}/oauth/introspect/",
        service_token=resolved_token,
        resource=f"{public_origin.rstrip('/')}/mcp",
        transport=transport,
    )
