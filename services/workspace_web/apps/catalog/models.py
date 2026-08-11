from __future__ import annotations

import uuid
from pathlib import PurePath
from typing import ClassVar

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone

from apps.workspace.models import Project

SAFE_NAME = RegexValidator(
    regex=r"^[a-z][a-z0-9_]{0,62}$",
    message="use a lower-case semantic identifier",
)
SAFE_SOURCE_IDENTIFIER = RegexValidator(
    regex=r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$",
    message="source identifier must be a table or schema.table name",
)


class DataSource(models.Model):
    class AdapterType(models.TextChoices):
        MOCK = "MOCK", "Mock"
        HTTP_API = "HTTP_API", "HTTP API"
        POSTGRES = "POSTGRES", "PostgreSQL"
        SUPERSET = "SUPERSET", "Superset"
        FILE = "FILE", "Private file"
        CLICKHOUSE = "CLICKHOUSE", "ClickHouse"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="data_sources")
    name = models.CharField(max_length=160)
    adapter_type = models.CharField(max_length=24, choices=AdapterType.choices)
    config = models.JSONField(default=dict, blank=True)
    credential_file = models.CharField(max_length=500, blank=True)
    is_enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    def clean(self) -> None:
        super().clean()
        if isinstance(self.config, dict):
            forbidden = {
                "access_key",
                "api_key",
                "credential",
                "database_url",
                "dsn",
                "password",
                "secret",
                "token",
            }
            if any(str(key).casefold() in forbidden for key in self.config):
                raise ValidationError({"config": "secrets must be stored in a mounted file"})
        if self.credential_file:
            path = PurePath(self.credential_file)
            if not path.is_absolute() or ".." in path.parts:
                raise ValidationError({"credential_file": "credential path must be absolute"})


class Dataset(models.Model):
    class Classification(models.TextChoices):
        INTERNAL = "INTERNAL", "Внутренние"
        CONFIDENTIAL = "CONFIDENTIAL", "Конфиденциальные"
        RESTRICTED = "RESTRICTED", "Ограниченные"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="datasets")
    source = models.ForeignKey(DataSource, on_delete=models.PROTECT, related_name="datasets")
    name = models.CharField(max_length=160)
    slug = models.SlugField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    source_identifier = models.CharField(max_length=128, validators=[SAFE_SOURCE_IDENTIFIER])
    classification = models.CharField(max_length=20, choices=Classification.choices)
    is_enabled = models.BooleanField(default=True)
    sync_row_limit = models.PositiveIntegerField(default=200)
    max_result_rows = models.PositiveIntegerField(default=1000)
    max_result_bytes = models.PositiveIntegerField(default=1_000_000)
    statement_timeout_ms = models.PositiveIntegerField(default=5_000)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(sync_row_limit__gte=1) & models.Q(sync_row_limit__lte=1000),
                name="dataset_sync_limit_range",
            ),
            models.CheckConstraint(
                condition=models.Q(max_result_rows__gte=1) & models.Q(max_result_rows__lte=1000),
                name="dataset_max_rows_range",
            ),
            models.CheckConstraint(
                condition=models.Q(max_result_bytes__gte=1024)
                & models.Q(max_result_bytes__lte=50_000_000),
                name="dataset_byte_cap_range",
            ),
            models.CheckConstraint(
                condition=models.Q(statement_timeout_ms__gte=100)
                & models.Q(statement_timeout_ms__lte=60_000),
                name="dataset_timeout_range",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.source_id and self.project_id and self.source.project_id != self.project_id:
            raise ValidationError({"source": "source and dataset must belong to one project"})
        if self.sync_row_limit > self.max_result_rows:
            raise ValidationError({"sync_row_limit": "sync limit cannot exceed the row cap"})


class DatasetField(models.Model):
    class Kind(models.TextChoices):
        METRIC = "METRIC", "Метрика"
        DIMENSION = "DIMENSION", "Измерение"

    class Aggregation(models.TextChoices):
        NONE = "NONE", "Нет"
        COUNT = "COUNT", "Количество"
        COUNT_DISTINCT = "COUNT_DISTINCT", "Уникальные"
        SUM = "SUM", "Сумма"
        AVG = "AVG", "Среднее"
        MIN = "MIN", "Минимум"
        MAX = "MAX", "Максимум"

    class Masking(models.TextChoices):
        NONE = "NONE", "Нет"
        PARTIAL = "PARTIAL", "Частично"
        HASH = "HASH", "Хеш"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dataset = models.ForeignKey(Dataset, on_delete=models.CASCADE, related_name="fields")
    name = models.CharField(max_length=63, validators=[SAFE_NAME])
    label = models.CharField(max_length=160)
    source_name = models.CharField(max_length=63, validators=[SAFE_NAME])
    kind = models.CharField(max_length=12, choices=Kind.choices)
    aggregation = models.CharField(
        max_length=20,
        choices=Aggregation.choices,
        default=Aggregation.NONE,
    )
    data_type = models.CharField(max_length=24, default="string")
    filterable = models.BooleanField(default=False)
    sortable = models.BooleanField(default=False)
    is_exposed = models.BooleanField(default=True)
    allowed_by_default = models.BooleanField(default=False)
    masking = models.CharField(max_length=12, choices=Masking.choices, default=Masking.NONE)

    class Meta:
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=("dataset", "name"), name="unique_dataset_field_name"),
        ]


class DatasetFieldGrant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="dataset_field_grants",
    )
    field = models.ForeignKey(DatasetField, on_delete=models.CASCADE, related_name="user_grants")
    can_view = models.BooleanField(default=True)
    can_filter = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=("user", "field"), name="unique_user_dataset_field"),
        ]


class QueryJob(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Ожидает"
        RUNNING = "RUNNING", "Выполняется"
        COMPLETE = "COMPLETE", "Готово"
        FAILED = "FAILED", "Ошибка"
        CANCELLED = "CANCELLED", "Отменено"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="query_jobs",
    )
    dataset = models.ForeignKey(Dataset, on_delete=models.PROTECT, related_name="query_jobs")
    plan = models.JSONField()
    query_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    row_count = models.PositiveIntegerField(null=True, blank=True)
    byte_count = models.PositiveIntegerField(null=True, blank=True)
    result = models.JSONField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
