from __future__ import annotations

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST

from apps.security.middleware import request_fingerprint

from .models import User
from .services import (
    MfaRequired,
    accept_invitation_and_prepare_login,
    complete_mfa_login,
    create_sensitive_session,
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


def _set_sensitive_cookie(response: HttpResponse, token: str) -> None:
    response.set_cookie(
        settings.FBM_SENSITIVE_COOKIE_NAME,
        token,
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Strict",
        max_age=settings.FBM_SENSITIVE_SESSION_SECONDS,
    )


def _wants_html(request: HttpRequest) -> bool:
    return "text/html" in request.headers.get("Accept", "")


def _safe_next(request: HttpRequest) -> str:
    candidate = request.POST.get("next", request.GET.get("next", ""))
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=not settings.DEBUG,
    ):
        return candidate
    return ""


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
        return render(request, "accounts/login.html", {"next": _safe_next(request)})
    next_url = _safe_next(request)
    try:
        user = password_login(
            email=request.POST.get("email", ""),
            password=request.POST.get("password", ""),
            remote_addr=request.META.get("REMOTE_ADDR", ""),
            fingerprint=request_fingerprint(request),
        )
    except MfaRequired as required:
        if _wants_html(request):
            return render(
                request,
                "accounts/mfa_login.html",
                {
                    "challenge": required.challenge_token,
                    "enrollment_required": required.enrollment_required,
                    "next": next_url,
                },
                status=202,
            )
        return JsonResponse(
            {
                "mfa_required": True,
                "enrollment_required": required.enrollment_required,
                "challenge": required.challenge_token,
            },
            status=202,
        )
    except PermissionDenied:
        if _wants_html(request):
            return render(
                request,
                "accounts/login.html",
                {"error": "Неверные данные или временное ограничение", "next": next_url},
                status=403,
            )
        return JsonResponse({"error": "Неверные данные или временное ограничение"}, status=403)
    grant = create_user_session(user=user, fingerprint=request_fingerprint(request))
    response = (
        redirect(next_url or "workspace:dashboard")
        if _wants_html(request)
        else JsonResponse({"authenticated": True})
    )
    _set_session_cookie(response, grant.token)
    return response


@require_POST
def complete_mfa_view(request: HttpRequest) -> HttpResponse:
    next_url = _safe_next(request)
    try:
        grant = complete_mfa_login(
            challenge_token=request.POST.get("challenge", ""),
            code=request.POST.get("code", ""),
            fingerprint=request_fingerprint(request),
        )
    except PermissionDenied:
        if _wants_html(request):
            return render(
                request,
                "accounts/mfa_login.html",
                {
                    "error": "Неверный или истёкший код",
                    "challenge": request.POST.get("challenge", ""),
                    "next": next_url,
                },
                status=403,
            )
        return JsonResponse({"error": "Неверный или истёкший код"}, status=403)
    response = (
        redirect(next_url or "workspace:dashboard")
        if _wants_html(request)
        else JsonResponse({"authenticated": True})
    )
    _set_session_cookie(response, grant.token)
    return response


@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    if isinstance(request.user, User):
        revoke_all_sessions(request.user)
    response = (
        redirect("accounts:login")
        if _wants_html(request)
        else JsonResponse({"authenticated": False})
    )
    response.delete_cookie(settings.FBM_SESSION_COOKIE_NAME)
    response.delete_cookie(settings.FBM_SENSITIVE_COOKIE_NAME)
    return response


@require_POST
def step_up_view(request: HttpRequest) -> HttpResponse:
    user = request.user
    base_session = getattr(request, "fbm_session", None)
    if not isinstance(user, User) or base_session is None:
        return JsonResponse({"error": "Повторная проверка не пройдена"}, status=403)
    try:
        grant = create_sensitive_session(
            user=user,
            base_session=base_session,
            fingerprint=request_fingerprint(request),
            password=request.POST.get("password", ""),
            totp_code=request.POST.get("code", ""),
        )
    except PermissionDenied:
        return JsonResponse({"error": "Повторная проверка не пройдена"}, status=403)
    response = JsonResponse({"verified": True})
    _set_sensitive_cookie(response, grant.token)
    return response
