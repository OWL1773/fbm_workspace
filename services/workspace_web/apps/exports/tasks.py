from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from uuid import UUID, uuid4

from celery import shared_task
from django.db import transaction
from django.utils import timezone
from fbm_common.correlation import new_correlation_id

from apps.audit.writer import ActorChannel, AuditEventInput, EventStatus, append_audit_event
from apps.catalog.permissions import can_use_dataset
from apps.catalog.services import execute_plan

from .artifacts import render_artifact
from .models import ExportArtifact, ExportRequest
from .services import constrained_plan
from .storage import ExportStore, MinioExportStore


def build_export_artifact(request_id: UUID, *, store: ExportStore | None = None) -> ExportArtifact:
    object_store = store or MinioExportStore()
    with transaction.atomic():
        export = (
            ExportRequest.objects.select_for_update()
            .select_related("requested_by", "requested_by__role", "dataset", "dataset__source")
            .get(pk=request_id)
        )
        if hasattr(export, "artifact"):
            return export.artifact
        if export.status != ExportRequest.Status.APPROVED:
            raise PermissionError("export unavailable")
        if not can_use_dataset(export.requested_by, export.dataset, "dataset.export"):
            export.status = ExportRequest.Status.CANCELLED
            export.error_code = "PERMISSION_REVOKED"
            export.save(update_fields=("status", "error_code", "updated_at"))
            raise PermissionError("export unavailable")
        if hasattr(export, "approval") and export.approval.expires_at <= timezone.now():
            export.status = ExportRequest.Status.EXPIRED
            export.error_code = "APPROVAL_EXPIRED"
            export.save(update_fields=("status", "error_code", "updated_at"))
            raise PermissionError("export unavailable")
        export.status = ExportRequest.Status.PROCESSING
        export.save(update_fields=("status", "updated_at"))

    plan = constrained_plan(export)
    result = execute_plan(export.requested_by, plan, force_sync=True)
    manifest: dict[str, object] = {
        "byte_count": result.byte_count,
        "columns": result.columns,
        "dataset_id": str(export.dataset_id),
        "export_id": str(export.id),
        "format": export.format,
        "query_hash": export.query_hash,
        "row_count": result.row_count,
        "truncated": result.truncated,
    }
    rendered = render_artifact(export.format, result, manifest)
    if export.approved_max_bytes is None or len(rendered.content) > export.approved_max_bytes:
        ExportRequest.objects.filter(pk=export.id).update(
            status=ExportRequest.Status.FAILED,
            error_code="ARTIFACT_TOO_LARGE",
        )
        raise ValueError("export artifact exceeds approved size")
    suffix = uuid4()
    object_key = f"exports/{export.id}/{suffix}.{rendered.extension}"
    manifest_key = f"exports/{export.id}/{suffix}.manifest.json"
    object_store.put(object_key, rendered.content, rendered.content_type)
    try:
        object_store.put(manifest_key, rendered.manifest_content, "application/json")
        checksum = hashlib.sha256(rendered.content).hexdigest()
        expires_at = (
            export.approval.expires_at
            if hasattr(export, "approval")
            else timezone.now() + timedelta(hours=24)
        )
        with transaction.atomic():
            locked = ExportRequest.objects.select_for_update().get(pk=export.id)
            if locked.status != ExportRequest.Status.PROCESSING:
                raise PermissionError("export state changed")
            artifact = ExportArtifact.objects.create(
                request=locked,
                object_key=object_key,
                manifest_object_key=manifest_key,
                filename=f"fbm-export-{locked.id}.{rendered.extension}",
                content_type=rendered.content_type,
                size_bytes=len(rendered.content),
                sha256=checksum,
                manifest=json.loads(rendered.manifest_content),
                expires_at=expires_at,
            )
            locked.status = ExportRequest.Status.READY
            locked.version += 1
            locked.save(update_fields=("status", "version", "updated_at"))
        return artifact
    except Exception:
        object_store.delete(object_key)
        object_store.delete(manifest_key)
        raise


@shared_task(  # type: ignore[untyped-decorator]
    name="apps.exports.tasks.generate_export_artifact",
    acks_late=True,
    reject_on_worker_lost=True,
)
def generate_export_artifact(request_id: str) -> None:
    try:
        parsed_id = UUID(request_id)
    except ValueError:
        return
    try:
        artifact = build_export_artifact(parsed_id)
    except Exception:
        ExportRequest.objects.filter(
            pk=parsed_id,
            status__in=(ExportRequest.Status.APPROVED, ExportRequest.Status.PROCESSING),
        ).update(status=ExportRequest.Status.FAILED, error_code="GENERATION_FAILED")
        return
    from django.db import connections

    if "audit_writer" in connections.databases:
        append_audit_event(
            AuditEventInput(
                actor_user_id=artifact.request.requested_by_id,
                actor_channel=ActorChannel.WORKER,
                action="export.artifact.ready",
                resource_type="export",
                resource_id=artifact.request_id,
                status=EventStatus.SUCCESS,
                correlation_id=new_correlation_id(),
                metadata={
                    "export_id": str(artifact.request_id),
                    "byte_count": artifact.size_bytes,
                    "row_count": artifact.manifest.get("row_count", 0),
                    "sha256": artifact.sha256,
                },
            )
        )
