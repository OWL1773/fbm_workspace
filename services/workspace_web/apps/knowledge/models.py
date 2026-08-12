from __future__ import annotations

import uuid
from typing import ClassVar

from django.core.validators import RegexValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.files.models import Attachment
from apps.workspace.models import Project

SAFE_DOCUMENT_KEY = RegexValidator(
    regex=r"^[a-z][a-z0-9-]{0,99}$",
    message="use a lower-case knowledge document key",
)
SAFE_VERSION = RegexValidator(
    regex=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$",
    message="use a safe knowledge document version",
)


class KnowledgeDocument(models.Model):
    class Classification(models.TextChoices):
        INTERNAL = "INTERNAL", "Внутренние"
        CONFIDENTIAL = "CONFIDENTIAL", "Конфиденциальные"
        RESTRICTED = "RESTRICTED", "Ограниченные"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="knowledge_documents",
    )
    attachment = models.OneToOneField(
        Attachment,
        on_delete=models.PROTECT,
        related_name="knowledge_document",
    )
    document_key = models.CharField(max_length=100, validators=[SAFE_DOCUMENT_KEY])
    title = models.CharField(max_length=300)
    version = models.CharField(max_length=64, validators=[SAFE_VERSION])
    effective_date = models.DateField()
    source_sha256 = models.CharField(max_length=64)
    classification = models.CharField(
        max_length=20,
        choices=Classification.choices,
        default=Classification.INTERNAL,
    )
    structured_metadata = models.JSONField(default=dict, blank=True)
    mcp_visible = models.BooleanField(default=True)
    restricted_reason = models.CharField(max_length=120, blank=True)
    is_current = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("document_key", "-effective_date", "-created_at", "id")
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=("project", "document_key", "version"),
                name="unique_knowledge_document_version",
            ),
            models.UniqueConstraint(
                fields=("project", "document_key"),
                condition=Q(is_current=True),
                name="unique_current_knowledge_document",
            ),
            models.CheckConstraint(
                condition=Q(mcp_visible=False) | Q(restricted_reason=""),
                name="visible_knowledge_not_restricted",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=("project", "document_key", "is_current"),
                name="knowledge_document_lookup",
            ),
            models.Index(
                fields=("project", "mcp_visible", "is_current"),
                name="knowledge_document_visible",
            ),
        ]


class KnowledgeChunk(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        KnowledgeDocument,
        on_delete=models.CASCADE,
        related_name="chunks",
    )
    ordinal = models.PositiveIntegerField()
    heading_path = models.CharField(max_length=1000)
    start_line = models.PositiveIntegerField()
    end_line = models.PositiveIntegerField()
    text = models.TextField()
    text_sha256 = models.CharField(max_length=64)
    is_restricted = models.BooleanField(default=False)
    restricted_reason = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ("document", "ordinal", "id")
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=("document", "ordinal"),
                name="unique_knowledge_chunk_ordinal",
            ),
            models.CheckConstraint(
                condition=Q(start_line__gte=1) & Q(end_line__gte=F("start_line")),
                name="knowledge_chunk_line_range",
            ),
            models.CheckConstraint(
                condition=Q(is_restricted=True) | Q(restricted_reason=""),
                name="knowledge_chunk_restriction_reason",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=("document", "is_restricted", "ordinal"),
                name="knowledge_chunk_visibility",
            )
        ]
