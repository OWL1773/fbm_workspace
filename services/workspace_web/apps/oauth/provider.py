from __future__ import annotations

import base64
import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlparse
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.security_center.models import SecurityAlert

from .models import (
    OAuthAccessToken,
    OAuthAuthorizationCode,
    OAuthClient,
    OAuthRefreshToken,
    OAuthTokenFamily,
)

KNOWN_SCOPES = frozenset({"mcp:read", "mcp:write", "mcp:owner"})


class OAuthRequestDenied(PermissionDenied):
    """A deliberately non-specific OAuth request denial."""


@dataclass(frozen=True, slots=True)
class OAuthTokenGrant:
    access_token: str
    refresh_token: str
    expires_in: int
    scopes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PersonalTokenGrant:
    token: str
    expires_at: object


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _new_token(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(40)}"


def _resource() -> str:
    return str(getattr(settings, "FBM_MCP_RESOURCE", "https://fbm.internal/mcp")).rstrip("/")


def _allowed_scopes_for(user: User) -> set[str]:
    scopes = {"mcp:read"}
    if user.role.permissions.filter(codename__in=("project.edit", "dataset.export")).exists():
        scopes.add("mcp:write")
    if user.role.code == "OWNER":
        scopes.update(("mcp:write", "mcp:owner"))
    return scopes


def _validated_scopes(scopes: list[str], *, user: User | None = None) -> list[str]:
    normalized = list(dict.fromkeys(scope.strip() for scope in scopes if scope.strip()))
    if not normalized or not set(normalized).issubset(KNOWN_SCOPES):
        raise OAuthRequestDenied("invalid OAuth request")
    if user is not None and not set(normalized).issubset(_allowed_scopes_for(user)):
        raise OAuthRequestDenied("invalid OAuth request")
    return normalized


def _redirect_is_registration_safe(uri: str) -> bool:
    parsed = urlparse(uri)
    if parsed.fragment or parsed.username or parsed.password or not parsed.hostname:
        return False
    if parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
        return True
    configured = {
        origin.rstrip("/") for origin in getattr(settings, "FBM_OAUTH_ALLOWED_REDIRECT_ORIGINS", [])
    }
    origin = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    return parsed.scheme == "https" and origin in configured


def register_client(
    *, name: str, redirect_uris: list[str], requested_scopes: list[str]
) -> OAuthClient:
    if (
        not name.strip()
        or not redirect_uris
        or any(not _redirect_is_registration_safe(uri) for uri in redirect_uris)
    ):
        raise OAuthRequestDenied("invalid OAuth request")
    scopes = _validated_scopes(requested_scopes)
    return OAuthClient.objects.create(
        client_id=f"fbm_{secrets.token_urlsafe(24)}",
        name=name.strip()[:160],
        redirect_uris=list(dict.fromkeys(redirect_uris)),
        allowed_scopes=scopes,
    )


def _valid_client_request(
    client: OAuthClient,
    *,
    redirect_uri: str,
    scopes: list[str],
    resource: str,
    user: User,
) -> list[str]:
    normalized = _validated_scopes(scopes, user=user)
    if (
        not client.is_active
        or redirect_uri not in client.redirect_uris
        or not set(normalized).issubset(set(client.allowed_scopes))
        or resource.rstrip("/") != _resource()
    ):
        raise OAuthRequestDenied("invalid OAuth request")
    return normalized


def create_authorization_code(
    *,
    user: User,
    client: OAuthClient,
    redirect_uri: str,
    code_challenge: str,
    scopes: list[str],
    resource: str,
) -> str:
    normalized = _valid_client_request(
        client,
        redirect_uri=redirect_uri,
        scopes=scopes,
        resource=resource,
        user=user,
    )
    if (
        not user.is_active
        or user.access_revoked_at is not None
        or re.fullmatch(r"[A-Za-z0-9_-]{43,128}", code_challenge) is None
    ):
        raise OAuthRequestDenied("invalid OAuth request")
    raw_code = _new_token("fbmc")
    OAuthAuthorizationCode.objects.create(
        code_hash=token_hash(raw_code),
        user=user,
        client=client,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        scopes=normalized,
        resource=_resource(),
        expires_at=timezone.now() + timedelta(minutes=5),
    )
    return raw_code


def _s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _mint_tokens(
    *, user: User, client: OAuthClient, family: OAuthTokenFamily, scopes: list[str]
) -> OAuthTokenGrant:
    now = timezone.now()
    access_seconds = int(getattr(settings, "FBM_OAUTH_ACCESS_SECONDS", 3600))
    refresh_seconds = int(getattr(settings, "FBM_OAUTH_REFRESH_SECONDS", 30 * 24 * 3600))
    raw_access = _new_token("fbma")
    raw_refresh = _new_token("fbmr")
    OAuthAccessToken.objects.create(
        token_hash=token_hash(raw_access),
        token_prefix=raw_access[:16],
        user=user,
        client=client,
        family=family,
        scopes=scopes,
        resource=family.resource,
        expires_at=now + timedelta(seconds=access_seconds),
    )
    OAuthRefreshToken.objects.create(
        token_hash=token_hash(raw_refresh),
        token_prefix=raw_refresh[:16],
        family=family,
        user=user,
        client=client,
        scopes=scopes,
        resource=family.resource,
        expires_at=now + timedelta(seconds=refresh_seconds),
    )
    return OAuthTokenGrant(raw_access, raw_refresh, access_seconds, tuple(scopes))


@transaction.atomic
def exchange_authorization_code(
    *,
    raw_code: str,
    client_id: str,
    redirect_uri: str,
    code_verifier: str,
    resource: str,
) -> OAuthTokenGrant:
    now = timezone.now()
    if not 43 <= len(code_verifier) <= 128:
        raise OAuthRequestDenied("invalid OAuth request")
    try:
        code = (
            OAuthAuthorizationCode.objects.select_for_update()
            .select_related("user", "user__role", "client")
            .get(code_hash=token_hash(raw_code))
        )
    except OAuthAuthorizationCode.DoesNotExist as exc:
        raise OAuthRequestDenied("invalid OAuth request") from exc
    if (
        code.consumed_at is not None
        or code.expires_at <= now
        or code.client.client_id != client_id
        or code.redirect_uri != redirect_uri
        or code.resource != resource.rstrip("/")
        or not code.user.is_active
        or code.user.access_revoked_at is not None
    ):
        raise OAuthRequestDenied("invalid OAuth request")
    try:
        actual_challenge = _s256(code_verifier)
    except (UnicodeEncodeError, ValueError) as exc:
        raise OAuthRequestDenied("invalid OAuth request") from exc
    if not secrets.compare_digest(actual_challenge, code.code_challenge):
        raise OAuthRequestDenied("invalid OAuth request")
    code.consumed_at = now
    code.save(update_fields=("consumed_at",))
    family = OAuthTokenFamily.objects.create(
        user=code.user, client=code.client, resource=code.resource
    )
    return _mint_tokens(user=code.user, client=code.client, family=family, scopes=code.scopes)


def _revoke_family(family: OAuthTokenFamily, now: datetime) -> None:
    family.revoked_at = now
    family.save(update_fields=("revoked_at",))
    family.access_tokens.filter(revoked_at__isnull=True).update(revoked_at=now)
    family.refresh_tokens.filter(revoked_at__isnull=True).update(revoked_at=now)


def rotate_refresh_token(*, raw_token: str, client_id: str, resource: str) -> OAuthTokenGrant:
    now = timezone.now()
    reused_user_id = None
    grant = None
    with transaction.atomic():
        try:
            token = (
                OAuthRefreshToken.objects.select_for_update()
                .select_related("family", "user", "user__role", "client")
                .get(token_hash=token_hash(raw_token))
            )
        except OAuthRefreshToken.DoesNotExist as exc:
            raise OAuthRequestDenied("invalid OAuth request") from exc
        if token.rotated_at is not None:
            _revoke_family(token.family, now)
            reused_user_id = token.user_id
        elif (
            token.revoked_at is not None
            or token.family.revoked_at is not None
            or token.expires_at <= now
            or token.client.client_id != client_id
            or token.resource != resource.rstrip("/")
            or not token.user.is_active
            or token.user.access_revoked_at is not None
        ):
            raise OAuthRequestDenied("invalid OAuth request")
        else:
            token.rotated_at = now
            token.save(update_fields=("rotated_at",))
            grant = _mint_tokens(
                user=token.user,
                client=token.client,
                family=token.family,
                scopes=token.scopes,
            )
    if reused_user_id is not None:
        SecurityAlert.objects.create(
            rule_code="OAUTH_REFRESH_REUSE",
            severity=SecurityAlert.Severity.CRITICAL,
            actor_user_id=reused_user_id,
            action="oauth.refresh_reuse",
            correlation_id=uuid4(),
            metadata={"client_id": client_id},
        )
        raise OAuthRequestDenied("invalid OAuth request")
    if grant is None:  # pragma: no cover - defensive invariant
        raise OAuthRequestDenied("invalid OAuth request")
    return grant


def authenticate_access_token(
    raw_token: str, *, resource: str | None = None
) -> OAuthAccessToken | None:
    now = timezone.now()
    try:
        token = OAuthAccessToken.objects.select_related("user", "client", "family").get(
            token_hash=token_hash(raw_token)
        )
    except OAuthAccessToken.DoesNotExist:
        return None
    expected_resource = (resource or _resource()).rstrip("/")
    if (
        token.revoked_at is not None
        or token.expires_at <= now
        or token.resource != expected_resource
        or not token.user.is_active
        or token.user.access_revoked_at is not None
        or (token.family_id is not None and token.family and token.family.revoked_at is not None)
        or (token.client_id is not None and token.client and not token.client.is_active)
    ):
        return None
    OAuthAccessToken.objects.filter(pk=token.pk).update(last_used_at=now)
    token.last_used_at = now
    return token


def create_personal_access_token(
    *, user: User, scopes: list[str], name: str, valid_for: timedelta = timedelta(days=30)
) -> PersonalTokenGrant:
    normalized = _validated_scopes(scopes, user=user)
    if not user.is_active or user.access_revoked_at is not None or not name.strip():
        raise OAuthRequestDenied("invalid OAuth request")
    raw_token = _new_token("fbmp")
    expires_at = timezone.now() + valid_for
    OAuthAccessToken.objects.create(
        token_hash=token_hash(raw_token),
        token_prefix=raw_token[:16],
        kind=OAuthAccessToken.Kind.PERSONAL,
        name=name.strip()[:160],
        user=user,
        scopes=normalized,
        resource=_resource(),
        expires_at=expires_at,
    )
    return PersonalTokenGrant(token=raw_token, expires_at=expires_at)


def revoke_token(raw_token: str) -> None:
    now = timezone.now()
    digest = token_hash(raw_token)
    with transaction.atomic():
        access = OAuthAccessToken.objects.select_for_update().filter(token_hash=digest).first()
        if access is not None:
            access.revoked_at = now
            access.save(update_fields=("revoked_at",))
            if access.family_id is not None and access.family is not None:
                _revoke_family(access.family, now)
            return
        refresh = (
            OAuthRefreshToken.objects.select_for_update()
            .select_related("family")
            .filter(token_hash=digest)
            .first()
        )
        if refresh is not None:
            _revoke_family(refresh.family, now)
