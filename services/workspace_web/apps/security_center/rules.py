from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import connections, transaction
from django.utils import timezone
from fbm_common.correlation import new_correlation_id

from apps.accounts.models import (
    DatasetPermission,
    ProjectPermission,
    SensitiveSession,
    User,
    UserSession,
)
from apps.audit.writer import (
    ActorChannel,
    AuditEventInput,
    EventStatus,
    append_audit_event,
    sanitize_audit_metadata,
)

from .models import EmergencyLock, SecurityAlert

RULES: dict[str, tuple[str, str]] = {
    "finance.differential_probe": ("FINANCE_PROBE", SecurityAlert.Severity.HIGH),
    "auth.throttled": ("AUTH_BRUTE_FORCE", SecurityAlert.Severity.HIGH),
    "file.malware_detected": ("MALWARE", SecurityAlert.Severity.CRITICAL),
    "audit.verification_failed": ("AUDIT_TAMPER", SecurityAlert.Severity.CRITICAL),
    "oauth.refresh_reuse": ("TOKEN_REUSE", SecurityAlert.Severity.CRITICAL),
}

AuditSink = Callable[[AuditEventInput], object]


def _record(event: AuditEventInput, audit_sink: AuditSink | None) -> None:
    if audit_sink is not None:
        audit_sink(event)
    elif "audit_writer" in connections.databases:
        append_audit_event(event)


def evaluate_security_rules(event: AuditEventInput) -> list[SecurityAlert]:
    rule = RULES.get(event.action)
    if rule is None:
        return []
    rule_code, severity = rule
    alert = SecurityAlert.objects.create(
        rule_code=rule_code,
        severity=severity,
        actor_user_id=event.actor_user_id,
        action=event.action,
        correlation_id=event.correlation_id,
        metadata=sanitize_audit_metadata(event.metadata),
    )
    return [alert]


@transaction.atomic
def activate_emergency_lock(
    actor: User,
    *,
    reason: str,
    audit_sink: AuditSink | None = None,
    actor_channel: ActorChannel = ActorChannel.WEB,
    correlation_id: UUID | None = None,
) -> EmergencyLock:
    if actor.role.code != "OWNER" or not actor.is_active:
        raise PermissionDenied("owner role required")
    now = timezone.now()
    lock, _ = EmergencyLock.objects.select_for_update().get_or_create(singleton=True)
    lock.is_active = True
    lock.reason = reason[:500]
    lock.activated_at = now
    lock.activated_by = actor
    lock.released_at = None
    lock.released_by = None
    lock.save()
    affected = User.objects.exclude(pk=actor.pk)
    affected_count = affected.count()
    affected.update(access_revoked_at=now)
    UserSession.objects.filter(revoked_at__isnull=True).update(revoked_at=now)
    SensitiveSession.objects.filter(revoked_at__isnull=True).update(revoked_at=now)
    from apps.oauth.models import OAuthAccessToken, OAuthRefreshToken, OAuthTokenFamily

    OAuthAccessToken.objects.filter(revoked_at__isnull=True).update(revoked_at=now)
    OAuthRefreshToken.objects.filter(revoked_at__isnull=True).update(revoked_at=now)
    OAuthTokenFamily.objects.filter(revoked_at__isnull=True).update(revoked_at=now)
    from apps.exports.models import DownloadGrant, ExportRequest

    ExportRequest.objects.filter(
        status__in=(
            ExportRequest.Status.PENDING_APPROVAL,
            ExportRequest.Status.APPROVED,
            ExportRequest.Status.PROCESSING,
        )
    ).update(status=ExportRequest.Status.CANCELLED, error_code="EMERGENCY_LOCK")
    DownloadGrant.objects.filter(used_at__isnull=True, revoked_at__isnull=True).update(
        revoked_at=now
    )
    ProjectPermission.objects.all().delete()
    DatasetPermission.objects.all().delete()
    _record(
        AuditEventInput(
            actor_user_id=actor.id,
            actor_channel=actor_channel,
            action="security.emergency_lock.activated",
            resource_type="workspace",
            status=EventStatus.SUCCESS,
            correlation_id=correlation_id or new_correlation_id(),
            metadata={"affected_users": affected_count},
        ),
        audit_sink,
    )
    return lock


@transaction.atomic
def release_emergency_lock(
    actor: User,
    *,
    audit_sink: AuditSink | None = None,
    actor_channel: ActorChannel = ActorChannel.WEB,
    correlation_id: UUID | None = None,
) -> EmergencyLock:
    if actor.role.code != "OWNER" or not actor.is_active:
        raise PermissionDenied("owner role required")
    lock = EmergencyLock.objects.select_for_update().get(singleton=True)
    lock.is_active = False
    lock.released_at = timezone.now()
    lock.released_by = actor
    lock.save(update_fields=("is_active", "released_at", "released_by"))
    _record(
        AuditEventInput(
            actor_user_id=actor.id,
            actor_channel=actor_channel,
            action="security.emergency_lock.released",
            resource_type="workspace",
            status=EventStatus.SUCCESS,
            correlation_id=correlation_id or new_correlation_id(),
        ),
        audit_sink,
    )
    return lock
