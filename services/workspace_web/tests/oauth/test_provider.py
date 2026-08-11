from __future__ import annotations

import base64
import hashlib
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from django.utils import timezone

pytestmark = pytest.mark.django_db


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _member(roles):
    from apps.accounts.models import User

    return User.objects.create_user(
        email="oauth-member@example.test",
        password="long synthetic password",
        role=roles["member"],
    )


def _client():
    from apps.oauth.provider import register_client

    return register_client(
        name="Codex test client",
        redirect_uris=["http://127.0.0.1:49152/callback"],
        requested_scopes=["mcp:read", "mcp:write"],
    )


def test_pkce_code_exchange_stores_only_hashes_and_binds_resource(roles) -> None:
    from apps.oauth.models import OAuthAccessToken, OAuthAuthorizationCode, OAuthRefreshToken
    from apps.oauth.provider import (
        OAuthRequestDenied,
        authenticate_access_token,
        create_authorization_code,
        exchange_authorization_code,
    )

    user = _member(roles)
    client = _client()
    verifier = "v" * 64
    raw_code = create_authorization_code(
        user=user,
        client=client,
        redirect_uri="http://127.0.0.1:49152/callback",
        code_challenge=_challenge(verifier),
        scopes=["mcp:read", "mcp:write"],
        resource="https://fbm.internal/mcp",
    )

    assert not OAuthAuthorizationCode.objects.filter(code_hash=raw_code).exists()
    with pytest.raises(OAuthRequestDenied):
        exchange_authorization_code(
            raw_code=raw_code,
            client_id=client.client_id,
            redirect_uri="http://127.0.0.1:49152/callback",
            code_verifier="wrong" * 16,
            resource="https://fbm.internal/mcp",
        )

    raw_code = create_authorization_code(
        user=user,
        client=client,
        redirect_uri="http://127.0.0.1:49152/callback",
        code_challenge=_challenge(verifier),
        scopes=["mcp:read"],
        resource="https://fbm.internal/mcp",
    )
    grant = exchange_authorization_code(
        raw_code=raw_code,
        client_id=client.client_id,
        redirect_uri="http://127.0.0.1:49152/callback",
        code_verifier=verifier,
        resource="https://fbm.internal/mcp",
    )

    assert not OAuthAccessToken.objects.filter(token_hash=grant.access_token).exists()
    assert not OAuthRefreshToken.objects.filter(token_hash=grant.refresh_token).exists()
    authenticated = authenticate_access_token(
        grant.access_token, resource="https://fbm.internal/mcp"
    )
    assert authenticated is not None
    assert authenticated.user_id == user.id
    assert authenticated.scopes == ["mcp:read"]
    assert authenticate_access_token(grant.access_token, resource="https://other.test/mcp") is None


def test_redirects_and_scopes_are_strictly_allowlisted(roles) -> None:
    from apps.oauth.provider import OAuthRequestDenied, create_authorization_code, register_client

    user = _member(roles)
    client = _client()
    verifier = "x" * 64
    with pytest.raises(OAuthRequestDenied):
        create_authorization_code(
            user=user,
            client=client,
            redirect_uri="https://attacker.test/callback",
            code_challenge=_challenge(verifier),
            scopes=["mcp:read"],
            resource="https://fbm.internal/mcp",
        )
    with pytest.raises(OAuthRequestDenied):
        create_authorization_code(
            user=user,
            client=client,
            redirect_uri="http://127.0.0.1:49152/callback",
            code_challenge=_challenge(verifier),
            scopes=["mcp:owner"],
            resource="https://fbm.internal/mcp",
        )
    with pytest.raises(OAuthRequestDenied):
        register_client(
            name="bad",
            redirect_uris=["http://10.0.0.9/callback"],
            requested_scopes=["mcp:read"],
        )


def test_refresh_rotation_reuse_revokes_whole_family_and_alerts(roles) -> None:
    from apps.oauth.models import OAuthAccessToken
    from apps.oauth.provider import (
        OAuthRequestDenied,
        create_authorization_code,
        exchange_authorization_code,
        rotate_refresh_token,
    )
    from apps.security_center.models import SecurityAlert

    user = _member(roles)
    client = _client()
    verifier = "r" * 64
    code = create_authorization_code(
        user=user,
        client=client,
        redirect_uri="http://127.0.0.1:49152/callback",
        code_challenge=_challenge(verifier),
        scopes=["mcp:read"],
        resource="https://fbm.internal/mcp",
    )
    first = exchange_authorization_code(
        raw_code=code,
        client_id=client.client_id,
        redirect_uri="http://127.0.0.1:49152/callback",
        code_verifier=verifier,
        resource="https://fbm.internal/mcp",
    )
    second = rotate_refresh_token(
        raw_token=first.refresh_token,
        client_id=client.client_id,
        resource="https://fbm.internal/mcp",
    )
    assert second.refresh_token != first.refresh_token

    with pytest.raises(OAuthRequestDenied):
        rotate_refresh_token(
            raw_token=first.refresh_token,
            client_id=client.client_id,
            resource="https://fbm.internal/mcp",
        )

    assert not OAuthAccessToken.objects.filter(
        family__refresh_tokens__token_hash=hashlib.sha256(
            second.refresh_token.encode()
        ).hexdigest(),
        revoked_at__isnull=True,
    ).exists()
    assert SecurityAlert.objects.filter(rule_code="OAUTH_REFRESH_REUSE").exists()


def test_expiry_user_disable_and_revocation_take_effect_immediately(roles) -> None:
    from apps.oauth.models import OAuthAccessToken
    from apps.oauth.provider import (
        authenticate_access_token,
        create_personal_access_token,
        revoke_token,
    )

    user = _member(roles)
    grant = create_personal_access_token(user=user, scopes=["mcp:read"], name="Codex")
    assert authenticate_access_token(grant.token, resource="https://fbm.internal/mcp") is not None

    token = OAuthAccessToken.objects.get()
    token.expires_at = timezone.now() - timedelta(seconds=1)
    token.save(update_fields=("expires_at",))
    assert authenticate_access_token(grant.token, resource="https://fbm.internal/mcp") is None

    fresh = create_personal_access_token(user=user, scopes=["mcp:read"], name="Codex 2")
    revoke_token(fresh.token)
    assert authenticate_access_token(fresh.token, resource="https://fbm.internal/mcp") is None

    third = create_personal_access_token(user=user, scopes=["mcp:read"], name="Codex 3")
    user.is_active = False
    user.save(update_fields=("is_active",))
    assert authenticate_access_token(third.token, resource="https://fbm.internal/mcp") is None


def test_oauth_metadata_and_introspection_are_no_store(roles, settings, tmp_path, client) -> None:
    from apps.oauth.provider import create_personal_access_token

    settings.FBM_MCP_RESOURCE = "https://fbm.internal/mcp"
    secret_file = tmp_path / "mcp-token"
    secret_file.write_text("service-secret")
    settings.MCP_INTERNAL_TOKEN_FILE = str(secret_file)
    user = _member(roles)
    grant = create_personal_access_token(user=user, scopes=["mcp:read"], name="Codex")

    metadata = client.get("/.well-known/oauth-authorization-server")
    assert metadata.status_code == 200
    assert metadata.json()["code_challenge_methods_supported"] == ["S256"]
    assert metadata["Cache-Control"] == "no-store, max-age=0"

    denied = client.post("/internal/v1/oauth/introspect/", {"token": grant.token})
    assert denied.status_code == 401
    response = client.post(
        "/internal/v1/oauth/introspect/",
        {"token": grant.token},
        HTTP_AUTHORIZATION="Bearer service-secret",
    )
    assert response.status_code == 200
    assert response.json()["active"] is True
    assert response.json()["sub"] == str(user.id)
    assert grant.token not in response.content.decode()


def test_dynamic_registration_authorization_and_token_http_flow(
    roles, authenticated_client, settings
) -> None:
    settings.FBM_MCP_RESOURCE = "https://fbm.internal/mcp"
    user = _member(roles)
    browser = authenticated_client(user)
    registered = browser.post(
        "/oauth/register",
        data=json.dumps(
            {
                "client_name": "Codex",
                "redirect_uris": ["http://127.0.0.1:49152/callback"],
                "scope": "mcp:read mcp:write",
            }
        ),
        content_type="application/json",
    )
    assert registered.status_code == 201
    client_id = registered.json()["client_id"]
    verifier = "z" * 64
    payload = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": "http://127.0.0.1:49152/callback",
        "scope": "mcp:read",
        "state": "state-value",
        "code_challenge": _challenge(verifier),
        "code_challenge_method": "S256",
        "resource": "https://fbm.internal/mcp",
        "decision": "allow",
    }
    authorized = browser.post("/oauth/authorize", payload)
    assert authorized.status_code == 302
    redirect_values = parse_qs(urlparse(authorized["Location"]).query)
    assert redirect_values["state"] == ["state-value"]

    token = browser.post(
        "/oauth/token",
        {
            "grant_type": "authorization_code",
            "code": redirect_values["code"][0],
            "client_id": client_id,
            "redirect_uri": "http://127.0.0.1:49152/callback",
            "code_verifier": verifier,
            "resource": "https://fbm.internal/mcp",
        },
    )
    assert token.status_code == 200
    assert token.json()["token_type"] == "Bearer"
    assert token.json()["scope"] == "mcp:read"
    assert token["Cache-Control"] == "no-store, max-age=0"


def test_authorize_denial_cannot_be_turned_into_open_redirect(roles, authenticated_client) -> None:
    user = _member(roles)
    browser = authenticated_client(user)
    oauth_client = _client()
    response = browser.post(
        "/oauth/authorize",
        {
            "response_type": "code",
            "client_id": oauth_client.client_id,
            "redirect_uri": "https://attacker.test/callback",
            "scope": "mcp:read",
            "state": "state-value",
            "code_challenge": _challenge("q" * 64),
            "code_challenge_method": "S256",
            "resource": "https://fbm.internal/mcp",
            "decision": "deny",
        },
    )
    assert response.status_code == 400
    assert "attacker.test" not in response.headers.get("Location", "")
