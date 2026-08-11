from __future__ import annotations

from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts.models import User
from apps.accounts.services import require_sensitive_session

from .finance_client import FinanceUnavailable
from .models import Estimate
from .services import request_owner_result


@never_cache
@require_GET
def owner_estimate_detail(request: HttpRequest, estimate_id: UUID) -> HttpResponse:
    actor = request.user
    if (
        not isinstance(actor, User)
        or actor.role.code != "OWNER"
        or request.headers.get("X-FBM-Finance-Origin") != "true"
    ):
        raise PermissionDenied("local owner access required")
    require_sensitive_session(request)
    estimate = get_object_or_404(Estimate, pk=estimate_id)
    try:
        result = request_owner_result(actor=actor, estimate=estimate)
    except FinanceUnavailable:
        return render(
            request,
            "estimates/owner_detail.html",
            {"error": "Финансовый расчёт временно недоступен"},
            status=503,
        )
    return render(
        request,
        "estimates/owner_detail.html",
        {"estimate": estimate, "result": result},
    )
