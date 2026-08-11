from __future__ import annotations

import uuid
from typing import ClassVar

from django.conf import settings
from django.db import models
from django.utils import timezone


class SecurityAlert(models.Model):
    class Severity(models.TextChoices):
        LOW = "LOW", "Низкая"
        MEDIUM = "MEDIUM", "Средняя"
        HIGH = "HIGH", "Высокая"
        CRITICAL = "CRITICAL", "Критическая"

    class Status(models.TextChoices):
        OPEN = "OPEN", "Открыт"
        ACKNOWLEDGED = "ACKNOWLEDGED", "Принят"
        RESOLVED = "RESOLVED", "Закрыт"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    rule_code = models.CharField(max_length=100)
    severity = models.CharField(max_length=16, choices=Severity.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    actor_user_id = models.UUIDField(null=True, blank=True)
    action = models.CharField(max_length=100)
    correlation_id = models.UUIDField()
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=("status", "severity"), name="security_alert_status_severity")
        ]


class EmergencyLock(models.Model):
    singleton = models.BooleanField(primary_key=True, default=True, editable=False)
    is_active = models.BooleanField(default=False)
    reason = models.CharField(max_length=500, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    activated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="activated_emergency_locks",
    )
    released_at = models.DateTimeField(null=True, blank=True)
    released_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="released_emergency_locks",
    )
