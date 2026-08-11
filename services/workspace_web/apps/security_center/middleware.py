from __future__ import annotations

from collections.abc import Callable

from django.http import HttpRequest, HttpResponse, JsonResponse

from apps.accounts.models import User

from .models import EmergencyLock


class EmergencyLockMiddleware:
    ALLOWED_PREFIXES = ("/healthz", "/auth/login", "/auth/logout", "/security-center")

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        lock_active = EmergencyLock.objects.filter(singleton=True, is_active=True).exists()
        user = getattr(request, "user", None)
        is_owner = isinstance(user, User) and user.role.code == "OWNER" and user.is_active
        if lock_active and not is_owner and not request.path.startswith(self.ALLOWED_PREFIXES):
            return JsonResponse({"error": "workspace temporarily locked"}, status=423)
        return self.get_response(request)
