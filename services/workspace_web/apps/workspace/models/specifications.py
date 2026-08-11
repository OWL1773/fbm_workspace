from __future__ import annotations

import hashlib
from typing import Any, ClassVar

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from .base import UuidTimestampModel
from .projects import Project


class Specification(UuidTimestampModel):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Черновик"
        REVIEW = "REVIEW", "На согласовании"
        APPROVED = "APPROVED", "Утверждено"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="specifications")
    title = models.CharField(max_length=240)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_specifications"
    )

class SpecificationVersion(UuidTimestampModel):
    specification = models.ForeignKey(
        Specification, on_delete=models.CASCADE, related_name="versions"
    )
    version_number = models.PositiveIntegerField()
    body = models.TextField()
    content_hash = models.CharField(max_length=64, editable=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_specification_versions",
    )

    class Meta:
        ordering = ("version_number",)
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=("specification", "version_number"), name="unique_specification_version"
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ValidationError("specification versions are immutable")
        self.content_hash = hashlib.sha256(self.body.encode("utf-8")).hexdigest()
        super().save(*args, **kwargs)
