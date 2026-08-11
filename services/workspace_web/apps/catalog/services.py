from __future__ import annotations

import os
from collections.abc import Callable
from uuid import UUID

from django.db import connections, transaction
from django.utils import timezone
from fbm_common.correlation import new_correlation_id

from apps.accounts.models import User
from apps.audit.writer import ActorChannel, AuditEventInput, EventStatus, append_audit_event

from .adapters.base import AdapterUnavailable, DataSourceAdapter, validated_credential_path
from .adapters.clickhouse import ClickHouseAdapter
from .adapters.file import FileAdapter, default_s3_client
from .adapters.http_api import HttpApiAdapter
from .adapters.mock import MockAdapter
from .adapters.postgres import PostgresAdapter
from .adapters.superset import SupersetAdapter
from .models import Dataset, DataSource, QueryJob
from .permissions import can_use_dataset
from .policy import QueryDenied
from .query_schema import QueryPlan, QueryResult

AuditSink = Callable[[AuditEventInput], object]


def _record(event: AuditEventInput, audit_sink: AuditSink | None) -> None:
    if audit_sink is not None:
        audit_sink(event)
    elif "audit_writer" in connections.databases:
        append_audit_event(event)


def _read_optional_credential(path: str) -> str:
    if not path:
        return ""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(validated_credential_path(path), flags)
    except OSError as exc:
        raise AdapterUnavailable("data source credentials unavailable") from exc
    try:
        value = os.read(descriptor, 16_385)
    finally:
        os.close(descriptor)
    if len(value) > 16_384:
        raise AdapterUnavailable("data source credentials unavailable")
    try:
        return value.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        raise AdapterUnavailable("data source credentials unavailable") from exc


def adapter_for(source: DataSource) -> DataSourceAdapter:
    config = source.config if isinstance(source.config, dict) else {}
    match source.adapter_type:
        case DataSource.AdapterType.MOCK:
            return MockAdapter(config)
        case DataSource.AdapterType.POSTGRES:
            return PostgresAdapter(config, source.credential_file)
        case DataSource.AdapterType.HTTP_API:
            return HttpApiAdapter(config, _read_optional_credential(source.credential_file))
        case DataSource.AdapterType.SUPERSET:
            return SupersetAdapter(config, _read_optional_credential(source.credential_file))
        case DataSource.AdapterType.FILE:
            return FileAdapter(config, s3_client=default_s3_client())
        case DataSource.AdapterType.CLICKHOUSE:
            return ClickHouseAdapter(config, source.credential_file)
        case _:
            raise AdapterUnavailable("data source adapter unavailable")


def _authorized_dataset(actor: User, plan: QueryPlan) -> Dataset:
    try:
        dataset = Dataset.objects.select_related("source").get(
            pk=plan.dataset_id,
            source_id=plan.source_id,
        )
    except Dataset.DoesNotExist as exc:
        raise QueryDenied("dataset unavailable") from exc
    if not can_use_dataset(actor, dataset, "dataset.query"):
        raise QueryDenied("dataset unavailable")
    if (
        dataset.source_identifier != plan.source_identifier
        or dataset.source.adapter_type != plan.adapter_type
    ):
        raise QueryDenied("query plan is stale")
    current_fields = {
        field.name: field
        for field in dataset.fields.filter(
            name__in=[item.name for item in plan.projections] + [item.name for item in plan.filters]
        )
    }
    from .permissions import field_is_allowed

    for projection_item in plan.projections:
        field = current_fields.get(projection_item.name)
        if (
            field is None
            or not field_is_allowed(actor, dataset, field)
            or field.source_name != projection_item.source_name
            or field.kind != projection_item.kind
            or field.aggregation != projection_item.aggregation
            or field.masking != projection_item.masking
        ):
            raise QueryDenied("field unavailable")
    for filter_item in plan.filters:
        field = current_fields.get(filter_item.name)
        if (
            field is None
            or not field.filterable
            or not field_is_allowed(actor, dataset, field, for_filter=True)
            or field.source_name != filter_item.source_name
        ):
            raise QueryDenied("field unavailable")
    for order_item in plan.order_by:
        field = current_fields.get(order_item.name)
        if field is None or not field.sortable or not field_is_allowed(actor, dataset, field):
            raise QueryDenied("order field unavailable")
    return dataset


def execute_plan(
    actor: User,
    plan: QueryPlan,
    *,
    audit_sink: AuditSink | None = None,
    force_sync: bool = False,
    session_id: str = "",
    actor_channel: ActorChannel = ActorChannel.API,
    correlation_id: UUID | None = None,
) -> QueryResult:
    dataset = _authorized_dataset(actor, plan)
    event_correlation_id = correlation_id or new_correlation_id()
    if plan.execution_mode == "ASYNC" and not force_sync:
        job = QueryJob.objects.create(
            actor=actor,
            dataset=dataset,
            plan=plan.model_dump(mode="json"),
            query_hash=plan.query_hash,
        )
        from .tasks import run_query_job

        transaction.on_commit(lambda: run_query_job.delay(str(job.id)))
        _record(
            AuditEventInput(
                actor_user_id=actor.id,
                actor_channel=actor_channel,
                action="dataset.query.queued",
                resource_type="query_job",
                resource_id=job.id,
                status=EventStatus.SUCCESS,
                correlation_id=event_correlation_id,
                metadata={
                    "query_fingerprint": plan.query_hash,
                    "row_count": 0,
                    "safe": True,
                },
            ),
            audit_sink,
        )
        return QueryResult(
            status="QUEUED",
            columns=[],
            rows=[],
            row_count=0,
            byte_count=0,
            job_id=job.id,
        )

    result = adapter_for(dataset.source).execute(plan)
    session_marker = session_id[:36] if session_id else "service"
    watermark = f"{actor.email} · {timezone.now().isoformat()} · {session_marker}"
    result = result.model_copy(update={"watermark": watermark})
    _record(
        AuditEventInput(
            actor_user_id=actor.id,
            actor_channel=actor_channel,
            action="dataset.query.executed",
            resource_type="dataset",
            resource_id=dataset.id,
            status=EventStatus.SUCCESS,
            correlation_id=event_correlation_id,
            metadata={
                "query_fingerprint": plan.query_hash,
                "row_count": result.row_count,
                "byte_count": result.byte_count,
                "safe": True,
            },
        ),
        audit_sink,
    )
    return result
