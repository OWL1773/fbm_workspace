from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import connections, transaction
from django.utils import timezone
from fbm_common.correlation import new_correlation_id
from pydantic import BaseModel, ConfigDict, Field, field_validator

from apps.accounts.models import User
from apps.audit.writer import ActorChannel, AuditEventInput, EventStatus, append_audit_event
from apps.catalog.permissions import can_use_dataset
from apps.catalog.query_schema import QueryPlan

from .models import DownloadGrant, ExportApproval, ExportArtifact, ExportRequest
from .policy import ExportCommand, ExportDecision, evaluate_export

AuditSink = Callable[[AuditEventInput], object]


class ApprovalConstraints(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_rows: int = Field(ge=1, le=1000)
    max_bytes: int = Field(ge=1024, le=50_000_000)
    expires_at: datetime

    @field_validator("expires_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("approval expiry must include a timezone")
        return value


def _record(event: AuditEventInput, audit_sink: AuditSink | None) -> None:
    if audit_sink is not None:
        audit_sink(event)
    elif "audit_writer" in connections.databases:
        append_audit_event(event)


def _event(
    actor: User,
    action: str,
    request_id: UUID,
    status: EventStatus,
    *,
    channel: ActorChannel = ActorChannel.API,
    metadata: dict[str, object] | None = None,
    correlation_id: UUID | None = None,
) -> AuditEventInput:
    return AuditEventInput(
        actor_user_id=actor.id,
        actor_channel=channel,
        action=action,
        resource_type="export",
        resource_id=request_id,
        status=status,
        correlation_id=correlation_id or new_correlation_id(),
        metadata=metadata or {},
    )


def _queue_export(request_id: UUID) -> None:
    from .tasks import generate_export_artifact

    generate_export_artifact.delay(str(request_id))


@transaction.atomic
def create_export_request(
    actor: User,
    command: ExportCommand,
    *,
    audit_sink: AuditSink | None = None,
    actor_channel: ActorChannel = ActorChannel.API,
    correlation_id: UUID | None = None,
) -> ExportRequest:
    try:
        locked_actor = User.objects.select_for_update().select_related("role").get(pk=actor.pk)
    except User.DoesNotExist as exc:
        raise PermissionDenied("export unavailable") from exc
    decision, plan = evaluate_export(locked_actor, command)
    if decision == ExportDecision.DENY:
        raise PermissionDenied("export unavailable")
    is_small = decision == ExportDecision.ALLOW_SMALL_EXPORT
    export = ExportRequest.objects.create(
        requested_by=locked_actor,
        dataset_id=command.dataset_id,
        query_plan=plan.model_dump(mode="json"),
        query_hash=plan.query_hash,
        format=command.format,
        reason=command.reason,
        status=(
            ExportRequest.Status.APPROVED if is_small else ExportRequest.Status.PENDING_APPROVAL
        ),
        approved_max_rows=plan.limit if is_small else None,
        approved_max_bytes=min(plan.byte_limit, 1_000_000) if is_small else None,
    )
    _record(
        _event(
            locked_actor,
            "export.requested",
            export.id,
            EventStatus.SUCCESS,
            channel=actor_channel,
            metadata={
                "export_id": str(export.id),
                "query_fingerprint": plan.query_hash,
                "row_count": plan.limit,
                "safe": True,
            },
            correlation_id=correlation_id,
        ),
        audit_sink,
    )
    if is_small:
        transaction.on_commit(lambda: _queue_export(export.id))
    return export


@transaction.atomic
def approve_export(
    owner: User,
    request_id: UUID,
    version: int,
    constraints: ApprovalConstraints,
    *,
    audit_sink: AuditSink | None = None,
) -> ExportApproval:
    if (
        not owner.is_active
        or owner.access_revoked_at is not None
        or owner.role.code != "OWNER"
        or not owner.role.permissions.filter(codename="export.approve").exists()
    ):
        raise PermissionDenied("owner approval required")
    try:
        export = (
            ExportRequest.objects.select_for_update().select_related("dataset").get(pk=request_id)
        )
    except ExportRequest.DoesNotExist as exc:
        raise PermissionDenied("export unavailable") from exc
    if export.version != version:
        raise PermissionDenied("stale export version")
    if export.status != ExportRequest.Status.PENDING_APPROVAL:
        raise PermissionDenied("export is not awaiting approval")
    now = timezone.now()
    if (
        constraints.expires_at <= now
        or constraints.expires_at > now + timedelta(days=1)
        or constraints.max_rows > export.dataset.max_result_rows
        or constraints.max_bytes > export.dataset.max_result_bytes
    ):
        raise PermissionDenied("approval constraints denied")
    approval = ExportApproval.objects.create(
        request=export,
        approved_by=owner,
        approved_request_version=version,
        max_rows=constraints.max_rows,
        max_bytes=constraints.max_bytes,
        expires_at=constraints.expires_at,
    )
    export.status = ExportRequest.Status.APPROVED
    export.approved_max_rows = constraints.max_rows
    export.approved_max_bytes = constraints.max_bytes
    export.version += 1
    export.save(
        update_fields=(
            "status",
            "approved_max_rows",
            "approved_max_bytes",
            "version",
            "updated_at",
        )
    )
    _record(
        _event(
            owner,
            "export.approved",
            export.id,
            EventStatus.SUCCESS,
            channel=ActorChannel.WEB,
            metadata={
                "export_id": str(export.id),
                "row_count": constraints.max_rows,
                "byte_count": constraints.max_bytes,
            },
        ),
        audit_sink,
    )
    transaction.on_commit(lambda: _queue_export(export.id))
    return approval


@transaction.atomic
def create_download_grant(
    actor: User,
    request_id: UUID,
    *,
    valid_for: timedelta = timedelta(minutes=10),
) -> tuple[DownloadGrant, str]:
    try:
        export = (
            ExportRequest.objects.select_for_update()
            .select_related("dataset", "dataset__source", "artifact")
            .get(pk=request_id, requested_by=actor)
        )
    except ExportRequest.DoesNotExist as exc:
        raise PermissionDenied("export unavailable") from exc
    now = timezone.now()
    if (
        export.status != ExportRequest.Status.READY
        or export.artifact.expires_at <= now
        or not can_use_dataset(actor, export.dataset, "dataset.export")
    ):
        raise PermissionDenied("export unavailable")
    raw_token = secrets.token_urlsafe(32)
    grant = DownloadGrant.objects.create(
        artifact=export.artifact,
        user=actor,
        token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
        expires_at=min(now + valid_for, export.artifact.expires_at),
    )
    return grant, raw_token


@transaction.atomic
def consume_download_grant(
    actor: User,
    raw_token: str,
    *,
    audit_sink: AuditSink | None = None,
) -> ExportArtifact:
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    try:
        grant = (
            DownloadGrant.objects.select_for_update()
            .select_related(
                "user",
                "user__role",
                "artifact",
                "artifact__request",
                "artifact__request__dataset",
                "artifact__request__dataset__source",
            )
            .get(token_hash=token_hash, user_id=actor.id)
        )
    except DownloadGrant.DoesNotExist as exc:
        raise PermissionDenied("download unavailable") from exc
    now = timezone.now()
    export = grant.artifact.request
    fresh_actor = grant.user
    if (
        grant.used_at is not None
        or grant.revoked_at is not None
        or grant.expires_at <= now
        or grant.artifact.expires_at <= now
        or export.status != ExportRequest.Status.READY
        or not can_use_dataset(fresh_actor, export.dataset, "dataset.export")
    ):
        raise PermissionDenied("download unavailable")
    grant.used_at = now
    grant.save(update_fields=("used_at",))
    _record(
        _event(
            fresh_actor,
            "export.downloaded",
            export.id,
            EventStatus.SUCCESS,
            channel=ActorChannel.WEB,
            metadata={
                "export_id": str(export.id),
                "byte_count": grant.artifact.size_bytes,
                "sha256": grant.artifact.sha256,
            },
        ),
        audit_sink,
    )
    return grant.artifact


def constrained_plan(export: ExportRequest) -> QueryPlan:
    plan = QueryPlan.model_validate(export.query_plan)
    if export.approved_max_rows is None or export.approved_max_bytes is None:
        raise PermissionDenied("export is not approved")
    return plan.model_copy(
        update={
            "limit": min(plan.limit, export.approved_max_rows),
            "byte_limit": min(plan.byte_limit, export.approved_max_bytes),
            "execution_mode": "SYNC",
        }
    )
