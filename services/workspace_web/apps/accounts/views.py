from __future__ import annotations

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.http import require_http_methods, require_POST

from apps.security.middleware import request_fingerprint

from .models import User
from .services import (
    MfaRequired,
    accept_invitation_and_prepare_login,
    complete_mfa_login,
    create_user_session,
    password_login,
    revoke_all_sessions,
)


def _set_session_cookie(response: HttpResponse, token: str) -> None:
    response.set_cookie(
        settings.FBM_SESSION_COOKIE_NAME,
        token,
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Strict",
        max_age=settings.FBM_SESSION_ABSOLUTE_SECONDS,
    )


@require_POST
def accept_invitation_view(request: HttpRequest) -> HttpResponse:
    try:
        onboarding = accept_invitation_and_prepare_login(
            raw_token=request.POST.get("token", ""),
            password=request.POST.get("password", ""),
            display_name=request.POST.get("display_name", ""),
            fingerprint=request_fingerprint(request),
        )
    except (PermissionDenied, ValidationError):
        return JsonResponse({"error": "Приглашение недействительно"}, status=403)
    if onboarding.mfa_enrollment is not None:
        enrollment = onboarding.mfa_enrollment
        return JsonResponse(
            {
                "authenticated": False,
                "mfa_enrollment": {
                    "secret": enrollment.secret,
                    "provisioning_uri": enrollment.provisioning_uri,
                    "recovery_codes": enrollment.recovery_codes,
                },
            },
            status=201,
        )
    if onboarding.session_grant is None:
        raise RuntimeError("onboarding result did not contain a login path")
    response = JsonResponse({"authenticated": True}, status=201)
    _set_session_cookie(response, onboarding.session_grant.token)
    return response


@require_http_methods(["GET", "POST"])
def login_view(request: HttpRequest) -> HttpResponse:
    if request.method == "GET":
        return JsonResponse({"title": "Вход", "mfa_supported": True})
    try:
        user = password_login(
            email=request.POST.get("email", ""),
            password=request.POST.get("password", ""),
            remote_addr=request.META.get("REMOTE_ADDR", ""),
            fingerprint=request_fingerprint(request),
        )
    except MfaRequired as required:
        return JsonResponse(
            {
                "mfa_required": True,
                "enrollment_required": required.enrollment_required,
                "challenge": required.challenge_token,
            },
            status=202,
        )
    except PermissionDenied:
        return JsonResponse({"error": "Неверные данные или временное ограничение"}, status=403)
    grant = create_user_session(user=user, fingerprint=request_fingerprint(request))
    response = JsonResponse({"authenticated": True})
    _set_session_cookie(response, grant.token)
    return response


@require_POST
def complete_mfa_view(request: HttpRequest) -> HttpResponse:
    try:
        grant = complete_mfa_login(
            challenge_token=request.POST.get("challenge", ""),
            code=request.POST.get("code", ""),
            fingerprint=request_fingerprint(request),
        )
    except PermissionDenied:
        return JsonResponse({"error": "Неверный или истёкший код"}, status=403)
    response = JsonResponse({"authenticated": True})
    _set_session_cookie(response, grant.token)
    return response


@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    if isinstance(request.user, User):
        revoke_all_sessions(request.user)
    response = JsonResponse({"authenticated": False})
    response.delete_cookie(settings.FBM_SESSION_COOKIE_NAME)
    response.delete_cookie(settings.FBM_SENSITIVE_COOKIE_NAME)
    return response
