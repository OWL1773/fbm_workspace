from __future__ import annotations

import uuid
from typing import ClassVar

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.workspace.models import Project


class Attachment(models.Model):
    class Status(models.TextChoices):
        QUARANTINED = "QUARANTINED", "Карантин"
        CLEAN = "CLEAN", "Проверен"
        REJECTED = "REJECTED", "Отклонён"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="attachments")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="uploaded_attachments"
    )
    original_name = models.CharField(max_length=255)
    object_key = models.CharField(max_length=500, unique=True)
    declared_mime = models.CharField(max_length=150)
    detected_mime = models.CharField(max_length=150)
    size_bytes = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUARANTINED)
    scan_result = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    scanned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=("project", "status"), name="files_attach_project_status")
        ]
