from __future__ import annotations

import hashlib
from collections.abc import Callable

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse

from apps.accounts.services import authenticate_session


class FbmHttpRequest(HttpRequest):
    fbm_fingerprint: str
    fbm_session: object | None


def request_fingerprint(request: HttpRequest) -> str:
    user_agent = request.headers.get("User-Agent", "")[:512]
    forwarded = request.headers.get("X-Forwarded-For", "")
    remote_addr = (
        forwarded.split(",", 1)[0].strip() if forwarded else request.META.get("REMOTE_ADDR", "")
    )
    return hashlib.sha256(f"{remote_addr}|{user_agent}".encode()).hexdigest()


class FbmSessionMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: FbmHttpRequest) -> HttpResponse:
        fingerprint = request_fingerprint(request)
        request.fbm_fingerprint = fingerprint
        request.fbm_session = None
        request.user = AnonymousUser()
        raw_token = request.COOKIES.get(settings.FBM_SESSION_COOKIE_NAME)
        if raw_token:
            try:
                session = authenticate_session(raw_token, fingerprint=fingerprint)
            except PermissionDenied:
                session = None
            if session is not None:
                request.fbm_session = session
                request.user = session.user
        return self.get_response(request)


class SensitiveNoStoreMiddleware:
    SENSITIVE_PREFIXES = (
        "/finance",
        "/security",
        "/auth/invitations",
        "/auth/mfa",
        "/auth/step-up",
        "/oauth",
        "/.well-known/oauth",
    )

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        if request.path.startswith(self.SENSITIVE_PREFIXES):
            response["Cache-Control"] = "no-store, max-age=0"
            response["Pragma"] = "no-cache"
        return response
