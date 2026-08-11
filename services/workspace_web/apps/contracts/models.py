from __future__ import annotations

import uuid
from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.files.models import Attachment
from apps.workspace.models import Project


class Contract(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Проект"
        ACTIVE = "ACTIVE", "Действует"
        EXPIRED = "EXPIRED", "Истёк"
        TERMINATED = "TERMINATED", "Расторгнут"
        UNKNOWN = "UNKNOWN", "Не определён"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="contracts")
    family_key = models.CharField(max_length=300, blank=True)
    title = models.CharField(max_length=300)
    normalized_number = models.CharField(max_length=120, blank=True)
    counterparty = models.CharField(max_length=300, blank=True)
    our_legal_entities = models.JSONField(default=list)
    signed_on = models.DateField(null=True, blank=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.UNKNOWN)
    subject = models.TextField(blank=True)
    total_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True)
    key_terms = models.JSONField(default=dict)
    risks = models.JSONField(default=list)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-signed_on", "normalized_number", "title", "id")
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=("project", "family_key"), name="contracts_project_family"),
            models.Index(fields=("project", "normalized_number"), name="contracts_project_number"),
            models.Index(fields=("project", "status"), name="contracts_project_status"),
        ]


class ContractDocument(models.Model):
    class Kind(models.TextChoices):
        CONTRACT = "CONTRACT", "Договор"
        ADDENDUM = "ADDENDUM", "Дополнительное соглашение"
        SPECIFICATION = "SPECIFICATION", "Техническое задание"
        APPENDIX = "APPENDIX", "Приложение"
        ESTIMATE = "ESTIMATE", "Смета"
        PROPOSAL = "PROPOSAL", "Коммерческое предложение"
        ACT = "ACT", "Акт"
        OTHER = "OTHER", "Иное"

    class ExtractionMethod(models.TextChoices):
        TEXT = "TEXT", "Текстовый слой"
        OCR = "OCR", "OCR"
        SHEET = "SHEET", "Таблица"
        NONE = "NONE", "Нет извлечения"

    class ExtractionStatus(models.TextChoices):
        PENDING = "PENDING", "Ожидает"
        READY = "READY", "Готов"
        NO_EXTRACTABLE_TEXT = "NO_EXTRACTABLE_TEXT", "Нет извлекаемого текста"
        FAILED = "FAILED", "Ошибка"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="contract_documents"
    )
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="documents")
    attachment = models.OneToOneField(
        Attachment, on_delete=models.PROTECT, related_name="contract_document"
    )
    title = models.CharField(max_length=300)
    kind = models.CharField(max_length=24, choices=Kind.choices, default=Kind.OTHER)
    document_date = models.DateField(null=True, blank=True)
    sha256 = models.CharField(max_length=64)
    version_label = models.CharField(max_length=120, blank=True)
    extraction_method = models.CharField(
        max_length=12, choices=ExtractionMethod.choices, default=ExtractionMethod.NONE
    )
    extraction_status = models.CharField(
        max_length=32, choices=ExtractionStatus.choices, default=ExtractionStatus.PENDING
    )
    extraction_quality = models.DecimalField(max_digits=4, decimal_places=3, null=True, blank=True)
    locator_count = models.PositiveIntegerField(default=0)
    structured_metadata = models.JSONField(default=dict)
    mcp_visible = models.BooleanField(default=True)
    restricted_reason = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ("contract", "document_date", "kind", "title", "id")
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=("project", "sha256"), name="unique_contract_document_project_sha"
            ),
            models.CheckConstraint(
                condition=Q(mcp_visible=False) | Q(restricted_reason=""),
                name="mcp_visible_contract_document_not_restricted",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=("project", "kind", "document_date"), name="contract_doc_lookup"),
            models.Index(fields=("contract", "mcp_visible"), name="contract_doc_visibility"),
        ]


class ContractSourceAlias(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        ContractDocument, on_delete=models.CASCADE, related_name="source_aliases"
    )
    source_path = models.CharField(max_length=1000)
    archive_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ("source_path", "id")
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=("document", "source_path"), name="unique_contract_source_alias"
            )
        ]


class ContractChunk(models.Model):
    class LocatorType(models.TextChoices):
        PAGE = "PAGE", "Страница"
        SHEET = "SHEET", "Лист"
        SECTION = "SECTION", "Раздел"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(ContractDocument, on_delete=models.CASCADE, related_name="chunks")
    locator_type = models.CharField(max_length=12, choices=LocatorType.choices)
    locator = models.CharField(max_length=240)
    ordinal = models.PositiveIntegerField()
    text = models.TextField()
    text_sha256 = models.CharField(max_length=64)
    is_restricted = models.BooleanField(default=False)
    restricted_reason = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ("document", "ordinal", "id")
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=("document", "ordinal"), name="unique_contract_chunk_ordinal"
            )
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=("document", "is_restricted"), name="contract_chunk_visibility")
        ]


class ContractImportRun(models.Model):
    class Status(models.TextChoices):
        RUNNING = "RUNNING", "Выполняется"
        COMPLETED = "COMPLETED", "Завершён"
        FAILED = "FAILED", "Ошибка"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="contract_imports")
    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="contract_imports"
    )
    archive_sha256 = models.CharField(max_length=64)
    manifest_sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RUNNING)
    expected_documents = models.PositiveIntegerField(default=0)
    imported_documents = models.PositiveIntegerField(default=0)
    expected_aliases = models.PositiveIntegerField(default=0)
    imported_aliases = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=120, blank=True)
    started_at = models.DateTimeField(default=timezone.now, editable=False)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-started_at", "-id")
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=("project", "manifest_sha256"), name="unique_contract_import_manifest"
            )
        ]
