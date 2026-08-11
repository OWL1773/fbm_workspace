from __future__ import annotations

import uuid
from typing import ClassVar

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.catalog.models import Dataset


class ExportRequest(models.Model):
    class Format(models.TextChoices):
        CSV = "CSV", "CSV"
        XLSX = "XLSX", "XLSX"
        JSONL = "JSONL", "JSON Lines"
        ZIP = "ZIP", "ZIP"

    class Status(models.TextChoices):
        PENDING_APPROVAL = "PENDING_APPROVAL", "Ожидает согласования"
        APPROVED = "APPROVED", "Согласовано"
        PROCESSING = "PROCESSING", "Создаётся"
        READY = "READY", "Готово"
        DENIED = "DENIED", "Отклонено"
        FAILED = "FAILED", "Ошибка"
        CANCELLED = "CANCELLED", "Отменено"
        EXPIRED = "EXPIRED", "Истекло"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="export_requests",
    )
    dataset = models.ForeignKey(Dataset, on_delete=models.PROTECT, related_name="export_requests")
    query_plan = models.JSONField()
    query_hash = models.CharField(max_length=64)
    format = models.CharField(max_length=8, choices=Format.choices)
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=24, choices=Status.choices)
    approved_max_rows = models.PositiveIntegerField(null=True, blank=True)
    approved_max_bytes = models.PositiveIntegerField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["-created_at"]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=("requested_by", "created_at"), name="export_actor_created"),
            models.Index(fields=("status", "created_at"), name="export_status_created"),
        ]


class ExportApproval(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request = models.OneToOneField(
        ExportRequest,
        on_delete=models.PROTECT,
        related_name="approval",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="export_approvals",
    )
    approved_request_version = models.PositiveIntegerField()
    max_rows = models.PositiveIntegerField()
    max_bytes = models.PositiveIntegerField()
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)


class ExportArtifact(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request = models.OneToOneField(
        ExportRequest,
        on_delete=models.PROTECT,
        related_name="artifact",
    )
    object_key = models.CharField(max_length=500, unique=True)
    manifest_object_key = models.CharField(max_length=500, unique=True)
    filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size_bytes = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    manifest = models.JSONField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()


class DownloadGrant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    artifact = models.ForeignKey(
        ExportArtifact,
        on_delete=models.PROTECT,
        related_name="download_grants",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="download_grants",
    )
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=("user", "expires_at"), name="download_user_expiry")
        ]
