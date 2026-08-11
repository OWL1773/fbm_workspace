from __future__ import annotations

from typing import ClassVar
from uuid import UUID

from django.conf import settings
from django.db import models

from .base import UuidTimestampModel
from .clients import Client


class Project(UuidTimestampModel):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Активен"
        PAUSED = "PAUSED", "Приостановлен"
        ARCHIVED = "ARCHIVED", "Архив"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="projects")
    name = models.CharField(max_length=240)
    code = models.CharField(max_length=50, unique=True)
    description = models.TextField(blank=True)
    internal_notes = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_projects"
    )

    class Meta:
        ordering = ("name", "id")
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=("status", "name"), name="workspace_project_status_name")
        ]

    @property
    def project_id(self) -> UUID:
        return self.id

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class ProjectMember(UuidTimestampModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="project_memberships"
    )
    title = models.CharField(max_length=120, blank=True)

    class Meta:
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=("project", "user"), name="unique_project_member")
        ]
