from __future__ import annotations

from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import connections
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.audit.verify import AuditVerificationResult, verify_audit_chain
from apps.security.health import collect_operational_health

from .models import EmergencyLock, SecurityAlert


def security_center(request: HttpRequest) -> HttpResponse:
    actor = request.user
    if not isinstance(actor, User) or actor.role.code not in {"OWNER", "AUDITOR"}:
        raise PermissionDenied
    alerts = Paginator(SecurityAlert.objects.all(), 50).get_page(request.GET.get("page", "1"))
    lock = EmergencyLock.objects.filter(singleton=True).first()
    audit_events = None
    audit_verification: AuditVerificationResult | None = None
    if "audit_reader" in connections.databases:
        event_query = AuditEvent.objects.using("audit_reader").all()
        action_filter = request.GET.get("action", "")[:100]
        status_filter = request.GET.get("status", "")[:16]
        if action_filter:
            event_query = event_query.filter(payload__action=action_filter)
        if status_filter in {"SUCCESS", "DENIED", "FAILED"}:
            event_query = event_query.filter(payload__status=status_filter)
        audit_events = Paginator(event_query.order_by("-sequence_no"), 50).get_page(
            request.GET.get("audit_page", "1")
        )
        audit_verification = verify_audit_chain()
    return render(
        request,
        "security_center/index.html",
        {
            "alerts": alerts,
            "emergency_lock": lock,
            "audit_events": audit_events,
            "audit_verification": audit_verification,
            "operational_health": collect_operational_health(),
        },
    )
