from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connections, transaction
from fbm_common.correlation import new_correlation_id

from apps.accounts.models import (
    DatasetPermission,
    Permission,
    ProjectPermission,
    User,
)
from apps.audit.writer import ActorChannel, AuditEventInput, EventStatus, append_audit_event
from apps.catalog.models import Dataset, DatasetField, DataSource
from apps.workspace.models import ActivityEvent, Client, Project, ProjectMember

FBMAPI_CREDENTIAL = "/run/secrets/data-sources/bi-fbmapi-superset.json"
MINDFUL42_CREDENTIAL = "/run/secrets/data-sources/bi-mindful42-superset.json"

FIELD_DEFAULTS: dict[str, object] = {
    "filterable": False,
    "sortable": False,
    "is_exposed": True,
    "allowed_by_default": True,
    "masking": DatasetField.Masking.NONE,
}

DATASET_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "slug": "fbm-social-overview",
        "source": "fbmapi",
        "name": "Социальные сети — актуальный срез",
        "description": (
            "Безопасные агрегаты FBM API по социальным сетям. fresh_channels_7d/30d — "
            "каналы со свежим снимком за соответствующий период; lag_hours показывает "
            "задержку источника. Для вопроса об активных YouTube-каналах используйте отдельный "
            "набор Maxstat с фиксированным окном 30 дней."
        ),
        "source_identifier": "social_current",
        "fields": {
            "platform": {
                "label": "Социальная сеть",
                "source_name": "social",
                "kind": DatasetField.Kind.DIMENSION,
                "aggregation": DatasetField.Aggregation.NONE,
                "data_type": "string",
                "filterable": True,
            },
            "total_channels": {
                "label": "Всего каналов",
                "source_name": "total_channels",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "integer",
            },
            "fresh_channels_7d": {
                "label": "Каналы со свежим снимком за 7 дней",
                "source_name": "fresh_channels_7d",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "integer",
            },
            "fresh_channels_30d": {
                "label": "Каналы со свежим снимком за 30 дней",
                "source_name": "fresh_channels_30d",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "integer",
            },
            "subscribers_total": {
                "label": "Суммарная аудитория",
                "source_name": "subscribers_total",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "integer",
            },
            "posts_known_total": {
                "label": "Известные публикации",
                "source_name": "posts_known_total",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "integer",
            },
            "latest_snapshot": {
                "label": "Последний снимок",
                "source_name": "latest_snapshot",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "datetime",
            },
            "lag_hours": {
                "label": "Задержка, часов",
                "source_name": "lag_hours",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "number",
            },
        },
    },
    {
        "slug": "maxstat-active-youtube-30d",
        "source": "mindful42",
        "name": "YouTube — активные каналы за 30 дней",
        "description": (
            "Уникальные YouTube-каналы, встречавшиеся в истории парсинга сегодня или в "
            "предыдущие 29 календарных дней UTC. Окно принудительно добавляется адаптером и "
            "не может быть снято пользователем. В ответе называйте определение и дату среза."
        ),
        "source_identifier": "youtube_active_30d",
        "fields": {
            "active_youtube_channels": {
                "label": "Активные YouTube-каналы за 30 дней",
                "source_name": "channel_id",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.COUNT_DISTINCT,
                "data_type": "integer",
            }
        },
    },
    {
        "slug": "maxstat-api-activity",
        "source": "mindful42",
        "name": "Maxstat API — сводка активности",
        "description": (
            "Агрегированная продуктовая сводка Maxstat API: запросы, пользователи, активные "
            "пользователи и свежесть. Не содержит email, паролей, платежей или выручки по людям."
        ),
        "source_identifier": "api_activity_summary",
        "fields": {
            "requests_total": {
                "label": "Всего запросов",
                "source_name": "requests_total",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "integer",
            },
            "api_users_total": {
                "label": "Всего пользователей API",
                "source_name": "api_users_total",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "integer",
            },
            "active_users_7d": {
                "label": "Активные пользователи API за 7 дней",
                "source_name": "api_active_users_7d",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "integer",
            },
            "active_users_30d": {
                "label": "Активные пользователи API за 30 дней",
                "source_name": "api_active_users_30d",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "integer",
            },
            "requests_7d": {
                "label": "Запросы за 7 дней",
                "source_name": "requests_7d",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "integer",
            },
            "requests_30d": {
                "label": "Запросы за 30 дней",
                "source_name": "requests_30d",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "integer",
            },
            "first_request_at": {
                "label": "Первый запрос",
                "source_name": "first_request_at",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "datetime",
            },
            "latest_request_at": {
                "label": "Последний запрос",
                "source_name": "latest_request_at",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.MAX,
                "data_type": "datetime",
            },
        },
    },
    {
        "slug": "maxstat-api-traffic",
        "source": "mindful42",
        "name": "Maxstat API/MCP — структура потребления",
        "description": (
            "Агрегаты потребления по транспорту и группе операций. Пользовательские "
            "идентификаторы, "
            "endpoint, платежи, возвраты и выручка не выдаются."
        ),
        "source_identifier": "api_events",
        "fields": {
            "transport": {
                "label": "Транспорт",
                "source_name": "transport",
                "kind": DatasetField.Kind.DIMENSION,
                "aggregation": DatasetField.Aggregation.NONE,
                "data_type": "string",
                "filterable": True,
            },
            "operation_group": {
                "label": "Группа операций",
                "source_name": "operation_group",
                "kind": DatasetField.Kind.DIMENSION,
                "aggregation": DatasetField.Aggregation.NONE,
                "data_type": "string",
                "filterable": True,
            },
            "request_count": {
                "label": "Число запросов",
                "source_name": "event_time",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.COUNT,
                "data_type": "integer",
            },
            "unique_users": {
                "label": "Уникальные пользователи",
                "source_name": "user_id",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.COUNT_DISTINCT,
                "data_type": "integer",
            },
            "requested_capacity": {
                "label": "Запрошенная ёмкость",
                "source_name": "requested_capacity",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.SUM,
                "data_type": "number",
            },
            "average_duration_seconds": {
                "label": "Среднее время ответа, секунд",
                "source_name": "duration",
                "kind": DatasetField.Kind.METRIC,
                "aggregation": DatasetField.Aggregation.AVG,
                "data_type": "number",
            },
        },
    },
)


def _save_source(
    *,
    project: Project,
    name: str,
    config: Mapping[str, object],
    credential_file: str,
) -> DataSource:
    source, _ = DataSource.objects.get_or_create(
        project=project,
        name=name,
        defaults={"adapter_type": DataSource.AdapterType.SUPERSET},
    )
    source.adapter_type = DataSource.AdapterType.SUPERSET
    source.config = dict(config)
    source.credential_file = credential_file
    source.is_enabled = True
    source.full_clean()
    source.save()
    return source


def _save_dataset(
    *,
    project: Project,
    source: DataSource,
    definition: Mapping[str, Any],
) -> Dataset:
    dataset, _ = Dataset.objects.get_or_create(
        slug=definition["slug"],
        defaults={"project": project, "source": source},
    )
    dataset.project = project
    dataset.source = source
    dataset.name = definition["name"]
    dataset.description = definition["description"]
    dataset.source_identifier = definition["source_identifier"]
    dataset.classification = Dataset.Classification.INTERNAL
    dataset.is_enabled = True
    dataset.sync_row_limit = 100
    dataset.max_result_rows = 100
    dataset.max_result_bytes = 250_000
    dataset.statement_timeout_ms = 30_000
    dataset.full_clean()
    dataset.save()

    fields = definition["fields"]
    dataset.fields.exclude(name__in=fields).delete()
    for name, overrides in fields.items():
        defaults = {**FIELD_DEFAULTS, **overrides}
        field, _ = DatasetField.objects.update_or_create(
            dataset=dataset,
            name=name,
            defaults=defaults,
        )
        field.full_clean()
    return dataset


class Command(BaseCommand):
    help = "Provision governed FBM/Maxstat Superset analytics without storing credentials"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--actor", required=True)

    @transaction.atomic
    def handle(self, *args: object, **options: str) -> None:
        del args
        try:
            actor = User.objects.select_related("role").get(
                email__iexact=options["actor"],
                is_active=True,
                access_revoked_at__isnull=True,
                role__code__in=("OWNER", "ADMIN"),
            )
            permission_map = Permission.objects.in_bulk(
                ("project.view", "dataset.metadata", "dataset.preview", "dataset.query"),
                field_name="codename",
            )
            if len(permission_map) != 4:
                raise CommandError("required permissions are not configured")

            client, _ = Client.objects.update_or_create(
                slug="fbm-internal",
                defaults={"name": "Внутренние проекты", "is_active": True},
            )
            project, created = Project.objects.get_or_create(
                code="ANALYTICS",
                defaults={
                    "client": client,
                    "name": "Аналитика FBM и Maxstat",
                    "created_by": actor,
                },
            )
            project.client = client
            project.name = "Аналитика FBM и Maxstat"
            project.description = (
                "Разрешённые агрегаты социальных сетей и продуктового использования Maxstat."
            )
            project.status = Project.Status.ACTIVE
            project.save()

            sources = {
                "fbmapi": _save_source(
                    project=project,
                    name="FBM API — социальные сети",
                    config={
                        "base_url": "https://bi.fbmapi.ru",
                        "allowed_hosts": ["bi.fbmapi.ru"],
                        "approved_datasets": {"social_current": 28},
                    },
                    credential_file=FBMAPI_CREDENTIAL,
                ),
                "mindful42": _save_source(
                    project=project,
                    name="Maxstat — продуктовая аналитика",
                    config={
                        "base_url": "https://bi.mindful42.ru",
                        "allowed_hosts": ["bi.mindful42.ru"],
                        "approved_datasets": {
                            "youtube_active_30d": {
                                "id": 57,
                                "rolling_days": {"column": "date_parsed", "days": 30},
                            },
                            "api_activity_summary": 169,
                            "api_events": 174,
                        },
                    },
                    credential_file=MINDFUL42_CREDENTIAL,
                ),
            }
            datasets = [
                _save_dataset(
                    project=project,
                    source=sources[definition["source"]],
                    definition=definition,
                )
                for definition in DATASET_DEFINITIONS
            ]

            active_users = User.objects.filter(
                is_active=True,
                access_revoked_at__isnull=True,
            )
            active_user_ids = list(active_users.values_list("id", flat=True))
            ProjectMember.objects.filter(project=project).exclude(user_id__in=active_user_ids).delete()
            ProjectPermission.objects.filter(project_id=project.id).exclude(
                user_id__in=active_user_ids
            ).delete()
            DatasetPermission.objects.filter(dataset_id__in=[item.id for item in datasets]).exclude(
                user_id__in=active_user_ids
            ).delete()
            for user in active_users:
                ProjectMember.objects.get_or_create(project=project, user=user)
                ProjectPermission.objects.get_or_create(
                    user=user,
                    project_id=project.id,
                    permission=permission_map["project.view"],
                )
                for dataset in datasets:
                    for codename in ("dataset.metadata", "dataset.preview", "dataset.query"):
                        DatasetPermission.objects.get_or_create(
                            user=user,
                            dataset_id=dataset.id,
                            permission=permission_map[codename],
                        )

            ActivityEvent.objects.get_or_create(
                project=project,
                action="analytics.provisioned",
                resource_type="project",
                resource_id=project.id,
                defaults={
                    "actor": actor,
                    "metadata": {
                        "source_type": "SUPERSET",
                        "affected_users": len(active_user_ids),
                        "object_count": len(datasets),
                    },
                },
            )
            if "audit_writer" in connections.databases:
                append_audit_event(
                    AuditEventInput(
                        actor_user_id=actor.id,
                        actor_channel=ActorChannel.SYSTEM,
                        action="analytics.provisioned",
                        resource_type="project",
                        resource_id=project.id,
                        status=EventStatus.SUCCESS,
                        correlation_id=new_correlation_id(),
                        metadata={
                            "source_type": "SUPERSET",
                            "affected_users": len(active_user_ids),
                            "object_count": len(datasets),
                        },
                    )
                )
        except (User.DoesNotExist, ValidationError) as exc:
            raise CommandError("analytics provisioning failed") from exc

        action = "created" if created else "updated"
        self.stdout.write(
            self.style.SUCCESS(
                f"Governed analytics {action}: {len(datasets)} datasets for "
                f"{len(active_user_ids)} active users"
            )
        )
