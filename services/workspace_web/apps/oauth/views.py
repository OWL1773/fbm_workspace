from __future__ import annotations

import hashlib
import json
import os
import secrets
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from uuid import UUID

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import User

from .models import OAuthAccessToken, OAuthClient
from .provider import (
    KNOWN_SCOPES,
    OAuthRequestDenied,
    authenticate_access_token,
    create_authorization_code,
    create_personal_access_token,
    exchange_authorization_code,
    register_client,
    revoke_token,
    rotate_refresh_token,
)


def _origin() -> str:
    return str(getattr(settings, "FBM_PUBLIC_ORIGIN", "https://fbm.internal")).rstrip("/")


def _resource() -> str:
    return str(getattr(settings, "FBM_MCP_RESOURCE", f"{_origin()}/mcp")).rstrip("/")


def _no_store[ResponseT: HttpResponse](response: ResponseT) -> ResponseT:
    response["Cache-Control"] = "no-store, max-age=0"
    response["Pragma"] = "no-cache"
    return response


def _oauth_error(error: str, *, status: int = 400) -> JsonResponse:
    return _no_store(JsonResponse({"error": error}, status=status))


def _scope_list(value: str) -> list[str]:
    return [scope for scope in value.split() if scope]


def _append_redirect(uri: str, values: dict[str, str]) -> str:
    parsed = urlparse(uri)
    query = list(parse_qsl(parsed.query, keep_blank_values=True)) + list(values.items())
    return urlunparse(parsed._replace(query=urlencode(query)))


def _authorization_params(request: HttpRequest) -> dict[str, str]:
    source = request.POST if request.method == "POST" else request.GET
    return {
        key: source.get(key, "")
        for key in (
            "response_type",
            "client_id",
            "redirect_uri",
            "scope",
            "state",
            "code_challenge",
            "code_challenge_method",
            "resource",
        )
    }


@require_GET
def authorization_server_metadata(request: HttpRequest) -> JsonResponse:
    del request
    response = JsonResponse(
        {
            "issuer": _origin(),
            "authorization_endpoint": f"{_origin()}/oauth/authorize",
            "token_endpoint": f"{_origin()}/oauth/token",
            "registration_endpoint": f"{_origin()}/oauth/register",
            "revocation_endpoint": f"{_origin()}/oauth/revoke",
            "scopes_supported": ["mcp:read", "mcp:write", "mcp:owner"],
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_methods_supported": ["none"],
            "code_challenge_methods_supported": ["S256"],
        }
    )
    return _no_store(response)


@csrf_exempt
@require_POST
def register_view(request: HttpRequest) -> JsonResponse:
    remote = request.META.get("REMOTE_ADDR", "")
    throttle_key = "fbm:oauth-register:" + hashlib.sha256(remote.encode()).hexdigest()
    attempts = int(cache.get(throttle_key, 0))
    if attempts >= 20:
        return _oauth_error("temporarily_unavailable", status=429)
    cache.set(throttle_key, attempts + 1, timeout=60 * 60)
    try:
        payload = json.loads(request.body or b"{}")
        client = register_client(
            name=str(payload.get("client_name", "Codex MCP client")),
            redirect_uris=list(payload.get("redirect_uris", [])),
            requested_scopes=_scope_list(str(payload.get("scope", "mcp:read mcp:write"))),
        )
    except (TypeError, ValueError, json.JSONDecodeError, OAuthRequestDenied):
        return _oauth_error("invalid_client_metadata")
    return _no_store(
        JsonResponse(
            {
                "client_id": client.client_id,
                "client_name": client.name,
                "redirect_uris": client.redirect_uris,
                "scope": " ".join(client.allowed_scopes),
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",  # nosec B105
            },
            status=201,
        )
    )


@require_http_methods(["GET", "POST"])
def authorize_view(request: HttpRequest) -> HttpResponse:
    params = _authorization_params(request)
    if not isinstance(request.user, User) or not request.user.is_active:
        login_url = reverse("accounts:login")
        return redirect(f"{login_url}?{urlencode({'next': request.get_full_path()})}")
    try:
        client = OAuthClient.objects.get(client_id=params["client_id"], is_active=True)
        if (
            params["response_type"] != "code"
            or params["code_challenge_method"] != "S256"
            or not params["state"]
            or params["redirect_uri"] not in client.redirect_uris
        ):
            raise OAuthRequestDenied("invalid OAuth request")
        scopes = _scope_list(params["scope"])
        if request.method == "GET":
            return _no_store(
                render(
                    request,
                    "oauth/authorize.html",
                    {"client": client, "params": params, "scopes": scopes},
                )
            )
        if request.POST.get("decision") != "allow":
            return redirect(
                _append_redirect(
                    params["redirect_uri"], {"error": "access_denied", "state": params["state"]}
                )
            )
        code = create_authorization_code(
            user=request.user,
            client=client,
            redirect_uri=params["redirect_uri"],
            code_challenge=params["code_challenge"],
            scopes=scopes,
            resource=params["resource"],
        )
    except (OAuthClient.DoesNotExist, OAuthRequestDenied):
        return _oauth_error("invalid_request")
    return redirect(
        _append_redirect(params["redirect_uri"], {"code": code, "state": params["state"]})
    )


@csrf_exempt
@require_POST
def token_view(request: HttpRequest) -> JsonResponse:
    try:
        grant_type = request.POST.get("grant_type", "")
        if grant_type == "authorization_code":
            grant = exchange_authorization_code(
                raw_code=request.POST.get("code", ""),
                client_id=request.POST.get("client_id", ""),
                redirect_uri=request.POST.get("redirect_uri", ""),
                code_verifier=request.POST.get("code_verifier", ""),
                resource=request.POST.get("resource", ""),
            )
        elif grant_type == "refresh_token":
            grant = rotate_refresh_token(
                raw_token=request.POST.get("refresh_token", ""),
                client_id=request.POST.get("client_id", ""),
                resource=request.POST.get("resource", ""),
            )
        else:
            return _oauth_error("unsupported_grant_type")
    except OAuthRequestDenied:
        return _oauth_error("invalid_grant")
    return _no_store(
        JsonResponse(
            {
                "access_token": grant.access_token,
                "token_type": "Bearer",  # nosec B105
                "expires_in": grant.expires_in,
                "refresh_token": grant.refresh_token,
                "scope": " ".join(grant.scopes),
            }
        )
    )


@csrf_exempt
@require_POST
def revoke_view(request: HttpRequest) -> JsonResponse:
    revoke_token(request.POST.get("token", ""))
    return _no_store(JsonResponse({}))


def _read_service_token() -> str:
    path = str(getattr(settings, "MCP_INTERNAL_TOKEN_FILE", "/run/secrets/mcp_internal_token"))
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        raw = os.read(descriptor, 1025)
    finally:
        os.close(descriptor)
    if not raw or len(raw) > 1024:
        raise OSError("invalid internal token")
    return raw.decode("utf-8").strip()


def _internal_request_allowed(request: HttpRequest) -> bool:
    supplied = request.headers.get("Authorization", "")
    if not supplied.startswith("Bearer "):
        return False
    try:
        expected = _read_service_token()
    except (OSError, UnicodeDecodeError):
        return False
    return bool(expected) and secrets.compare_digest(supplied[7:], expected)


@csrf_exempt
@require_POST
def introspect_view(request: HttpRequest) -> JsonResponse:
    if not _internal_request_allowed(request):
        return _no_store(JsonResponse({"active": False}, status=401))
    raw_token = request.POST.get("token", "")
    token = authenticate_access_token(raw_token, resource=_resource())
    if token is None:
        return _no_store(JsonResponse({"active": False}))
    oauth_client = token.client
    client_id = oauth_client.client_id if oauth_client is not None else f"personal:{token.id}"
    return _no_store(
        JsonResponse(
            {
                "active": True,
                "client_id": client_id,
                "scope": " ".join(token.scopes),
                "exp": int(token.expires_at.timestamp()),
                "sub": str(token.user_id),
                "resource": token.resource,
            }
        )
    )


@require_GET
def connections_view(request: HttpRequest) -> HttpResponse:
    if not isinstance(request.user, User):
        return redirect("accounts:login")
    tokens = (
        OAuthAccessToken.objects.filter(user=request.user)
        .select_related("client")
        .order_by("-created_at")
    )
    return _no_store(render(request, "oauth/connections.html", {"tokens": tokens}))


@require_POST
def create_personal_token_view(request: HttpRequest) -> HttpResponse:
    if not isinstance(request.user, User):
        return redirect("accounts:login")
    scopes = [scope for scope in request.POST.getlist("scope") if scope in KNOWN_SCOPES]
    try:
        grant = create_personal_access_token(
            user=request.user, scopes=scopes or ["mcp:read"], name=request.POST.get("name", "Codex")
        )
    except OAuthRequestDenied:
        return _no_store(
            render(request, "oauth/connections.html", {"error": "Токен не создан"}, status=403)
        )
    tokens = (
        OAuthAccessToken.objects.filter(user=request.user)
        .select_related("client")
        .order_by("-created_at")
    )
    return _no_store(
        render(
            request,
            "oauth/connections.html",
            {"tokens": tokens, "raw_token_once": grant.token, "expires_at": grant.expires_at},
            status=201,
        )
    )


@require_POST
def revoke_connection_view(request: HttpRequest, token_id: UUID) -> HttpResponse:
    if not isinstance(request.user, User):
        return redirect("accounts:login")
    token = OAuthAccessToken.objects.filter(pk=token_id, user=request.user).first()
    if token is not None and token.revoked_at is None:
        from django.utils import timezone

        token.revoked_at = timezone.now()
        token.save(update_fields=("revoked_at",))
    return redirect("oauth:connections")
