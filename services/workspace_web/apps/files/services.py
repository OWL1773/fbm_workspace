from __future__ import annotations

import hashlib
import io
import socket
import struct
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePath
from typing import Protocol, cast
from uuid import UUID, uuid4

import boto3
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import connections, transaction
from django.utils import timezone
from fbm_common.correlation import new_correlation_id

from apps.accounts.models import User
from apps.audit.writer import (
    ActorChannel,
    AuditEventInput,
    EventStatus,
    append_audit_event,
)
from apps.security_center.rules import evaluate_security_rules
from apps.workspace.models import Project
from apps.workspace.services.projects import project_for_action, projects_for

from .models import Attachment


class ObjectStore(Protocol):
    def put(self, key: str, content: bytes, content_type: str) -> None: ...

    def get(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...


class MalwareScanner(Protocol):
    def scan(self, content: bytes) -> tuple[bool, str]: ...


AuditSink = Callable[[AuditEventInput], object]


def _record_file_event(event: AuditEventInput, audit_sink: AuditSink | None) -> None:
    if audit_sink is not None:
        audit_sink(event)
    elif "audit_writer" in connections.databases:
        append_audit_event(event)
    evaluate_security_rules(event)


def _file_event(
    actor: User,
    action: str,
    attachment_id: UUID,
    status: EventStatus,
    *,
    actor_channel: ActorChannel = ActorChannel.WEB,
    metadata: dict[str, object] | None = None,
) -> AuditEventInput:
    return AuditEventInput(
        actor_user_id=actor.id,
        actor_channel=actor_channel,
        action=action,
        resource_type="attachment",
        resource_id=attachment_id,
        status=status,
        correlation_id=new_correlation_id(),
        metadata=metadata or {},
    )


class MinioObjectStore:
    def __init__(self) -> None:
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.MINIO_ENDPOINT,
            aws_access_key_id=settings.MINIO_ACCESS_KEY,
            aws_secret_access_key=settings.MINIO_SECRET_KEY,
        )

    def put(self, key: str, content: bytes, content_type: str) -> None:
        self.client.put_object(
            Bucket=settings.MINIO_ATTACHMENTS_BUCKET,
            Key=key,
            Body=content,
            ContentType=content_type,
        )

    def get(self, key: str) -> bytes:
        response = self.client.get_object(Bucket=settings.MINIO_ATTACHMENTS_BUCKET, Key=key)
        content: bytes = response["Body"].read()
        return content

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=settings.MINIO_ATTACHMENTS_BUCKET, Key=key)


class ClamAvScanner:
    def scan(self, content: bytes) -> tuple[bool, str]:
        with socket.create_connection(
            (settings.CLAMAV_HOST, settings.CLAMAV_PORT), timeout=10
        ) as conn:
            conn.sendall(b"zINSTREAM\0")
            for offset in range(0, len(content), 64 * 1024):
                chunk = content[offset : offset + 64 * 1024]
                conn.sendall(struct.pack("!I", len(chunk)) + chunk)
            conn.sendall(struct.pack("!I", 0))
            response = conn.recv(4096).rstrip(b"\0").decode("utf-8", errors="replace")
        return response.endswith("OK"), response[:255]


@dataclass(frozen=True, slots=True)
class DownloadedAttachment:
    filename: str
    content_type: str
    content: bytes
    sha256: str


def _safe_filename(name: str) -> str:
    has_unsafe_character = any(ord(character) < 32 for character in name) or '"' in name
    if (
        not name
        or len(name) > 255
        or "/" in name
        or "\\" in name
        or PurePath(name).name != name
        or has_unsafe_character
    ):
        raise ValidationError("unsafe attachment filename")
    return name


def _detect_mime(content: bytes) -> str:
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                names = frozenset(archive.namelist())
        except zipfile.BadZipFile:
            return "application/octet-stream"
        ooxml_base = {"[Content_Types].xml", "_rels/.rels"}
        if ooxml_base.issubset(names) and "word/document.xml" in names:
            return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if ooxml_base.issubset(names) and "xl/workbook.xml" in names:
            return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return "application/zip"
    if content.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") and (
        "WordDocument".encode("utf-16le") in content
    ):
        return "application/msword"
    if b"\x00" not in content:
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            pass
        else:
            return "text/plain"
    return "application/octet-stream"


def _validate_mime(declared: str, detected: str) -> None:
    compatible = {
        "text/plain": {"text/plain", "text/csv"},
        "application/pdf": {"application/pdf"},
        "image/png": {"image/png"},
        "image/jpeg": {"image/jpeg"},
        "application/msword": {"application/msword", "application/CDFV2"},
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        },
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        },
        "application/zip": {
            "application/zip",
            "application/x-zip-compressed",
        },
    }
    if declared not in compatible.get(detected, set()):
        raise ValidationError("declared MIME does not match file content")


def _validate_archive(content: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > settings.FBM_ZIP_MAX_FILES:
                raise ValidationError("archive contains too many files")
            total_uncompressed = 0
            total_compressed = 0
            for entry in entries:
                if entry.flag_bits & 0x1 or entry.filename.startswith(("/", "\\")):
                    raise ValidationError("archive contains unsafe entries")
                if ".." in PurePath(entry.filename).parts:
                    raise ValidationError("archive contains unsafe entries")
                total_uncompressed += entry.file_size
                total_compressed += max(entry.compress_size, 1)
            if total_uncompressed > settings.FBM_ZIP_MAX_UNCOMPRESSED_BYTES:
                raise ValidationError("archive expands beyond the allowed size")
            if (
                total_uncompressed / max(total_compressed, 1)
                > settings.FBM_ZIP_MAX_COMPRESSION_RATIO
            ):
                raise ValidationError("archive compression ratio is unsafe")
    except zipfile.BadZipFile as exc:
        raise ValidationError("archive is invalid") from exc


def _read_limited(upload: UploadedFile) -> bytes:
    declared_size = upload.size
    if declared_size is not None and declared_size > settings.FBM_UPLOAD_MAX_BYTES:
        raise ValidationError("attachment exceeds the allowed size")
    content = cast(bytes, upload.read(settings.FBM_UPLOAD_MAX_BYTES + 1))
    if len(content) > settings.FBM_UPLOAD_MAX_BYTES:
        raise ValidationError("attachment exceeds the allowed size")
    return content


def quarantine_upload(
    actor: User,
    upload: UploadedFile,
    project: Project,
    *,
    store: ObjectStore | None = None,
    audit_sink: AuditSink | None = None,
) -> Attachment:
    authorized_project = project_for_action(actor, project.id, "project.edit")
    filename = _safe_filename(upload.name or "")
    content = _read_limited(upload)
    detected_mime = _detect_mime(content)
    declared_mime = upload.content_type or "application/octet-stream"
    _validate_mime(declared_mime, detected_mime)
    if detected_mime in {
        "application/zip",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }:
        _validate_archive(content)
    checksum = hashlib.sha256(content).hexdigest()
    object_key = f"quarantine/{authorized_project.id}/{uuid4()}"
    object_store = store or MinioObjectStore()
    object_store.put(object_key, content, detected_mime)
    try:
        with transaction.atomic():
            attachment = Attachment.objects.create(
                project=authorized_project,
                uploaded_by=actor,
                original_name=filename,
                object_key=object_key,
                declared_mime=declared_mime,
                detected_mime=detected_mime,
                size_bytes=len(content),
                sha256=checksum,
            )
            _record_file_event(
                _file_event(
                    actor,
                    "file.upload.quarantined",
                    attachment.id,
                    EventStatus.SUCCESS,
                    metadata={
                        "project_id": str(authorized_project.id),
                        "size_bytes": len(content),
                        "detected_mime": detected_mime,
                        "sha256": checksum,
                    },
                ),
                audit_sink,
            )
        return attachment
    except Exception:
        object_store.delete(object_key)
        raise


@transaction.atomic
def scan_attachment(
    attachment_id: UUID,
    *,
    store: ObjectStore | None = None,
    scanner: MalwareScanner | None = None,
    audit_sink: AuditSink | None = None,
) -> Attachment:
    attachment = Attachment.objects.select_for_update().get(pk=attachment_id)
    if attachment.status != Attachment.Status.QUARANTINED:
        return attachment
    object_store = store or MinioObjectStore()
    content = object_store.get(attachment.object_key)
    clean, result = (scanner or ClamAvScanner()).scan(content)
    attachment.scanned_at = timezone.now()
    attachment.scan_result = result[:255]
    attachment.status = Attachment.Status.CLEAN if clean else Attachment.Status.REJECTED
    attachment.save(update_fields=("scanned_at", "scan_result", "status"))
    if not clean:
        transaction.on_commit(lambda: object_store.delete(attachment.object_key))
    action = "file.scan.clean" if clean else "file.malware_detected"
    _record_file_event(
        _file_event(
            attachment.uploaded_by,
            action,
            attachment.id,
            EventStatus.SUCCESS if clean else EventStatus.DENIED,
            actor_channel=ActorChannel.WORKER,
            metadata={
                "project_id": str(attachment.project_id),
                "scan_result": result[:255],
            },
        ),
        audit_sink,
    )
    return attachment


def authorized_download(
    actor: User,
    attachment_id: UUID,
    *,
    store: ObjectStore | None = None,
    audit_sink: AuditSink | None = None,
) -> DownloadedAttachment:
    try:
        attachment = Attachment.objects.select_related("project").get(pk=attachment_id)
    except Attachment.DoesNotExist as exc:
        _record_file_event(
            _file_event(actor, "file.download.denied", attachment_id, EventStatus.DENIED),
            audit_sink,
        )
        raise PermissionDenied("attachment unavailable") from exc
    if attachment.status != Attachment.Status.CLEAN:
        _record_file_event(
            _file_event(actor, "file.download.denied", attachment.id, EventStatus.DENIED),
            audit_sink,
        )
        raise PermissionDenied("attachment unavailable")
    if not projects_for(actor).filter(pk=attachment.project_id).exists():
        _record_file_event(
            _file_event(actor, "file.download.denied", attachment.id, EventStatus.DENIED),
            audit_sink,
        )
        raise PermissionDenied("attachment unavailable")
    content = (store or MinioObjectStore()).get(attachment.object_key)
    if hashlib.sha256(content).hexdigest() != attachment.sha256:
        _record_file_event(
            _file_event(
                actor,
                "file.download.denied",
                attachment.id,
                EventStatus.DENIED,
                metadata={"error_code": "checksum_mismatch"},
            ),
            audit_sink,
        )
        raise PermissionDenied("attachment integrity check failed")
    _record_file_event(
        _file_event(
            actor,
            "file.downloaded",
            attachment.id,
            EventStatus.SUCCESS,
            metadata={"project_id": str(attachment.project_id)},
        ),
        audit_sink,
    )
    return DownloadedAttachment(
        filename=attachment.original_name,
        content_type=attachment.detected_mime,
        content=content,
        sha256=attachment.sha256,
    )
