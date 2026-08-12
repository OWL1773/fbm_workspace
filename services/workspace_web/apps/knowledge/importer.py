from __future__ import annotations

import hashlib
import os
import re
import stat
from collections.abc import Callable
from datetime import date
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections, transaction
from fbm_common.correlation import new_correlation_id

from apps.accounts.models import User
from apps.audit.writer import ActorChannel, AuditEventInput, EventStatus, append_audit_event
from apps.files.models import Attachment
from apps.files.services import (
    MalwareScanner,
    ObjectStore,
    quarantine_upload,
    scan_attachment,
)
from apps.workspace.models import Project
from apps.workspace.services.projects import project_for_action

from .models import KnowledgeChunk, KnowledgeDocument
from .parser import parse_markdown

MAX_MARKDOWN_BYTES = 2 * 1024 * 1024
_DOCUMENT_KEY = re.compile(r"^[a-z][a-z0-9-]{0,99}$")
_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
AuditSink = Callable[[AuditEventInput], object]


def _read_markdown(source: Path) -> tuple[bytes, str]:
    if source.suffix.casefold() != ".md" or source.is_symlink():
        raise ValidationError("source must be a regular Markdown file")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(source, flags)
    except OSError as exc:
        raise ValidationError("source must be a regular Markdown file") from exc
    try:
        file_stat = os.fstat(descriptor)
        if not stat.S_ISREG(file_stat.st_mode) or file_stat.st_size > MAX_MARKDOWN_BYTES:
            raise ValidationError("source must be a regular Markdown file")
        content = os.read(descriptor, MAX_MARKDOWN_BYTES + 1)
    finally:
        os.close(descriptor)
    if len(content) > MAX_MARKDOWN_BYTES:
        raise ValidationError("source must be a regular Markdown file")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError("Markdown must be UTF-8") from exc
    if not text.strip():
        raise ValidationError("Markdown must not be empty")
    return content, text


def _validate_metadata(document_key: str, title: str, version: str) -> None:
    if not _DOCUMENT_KEY.fullmatch(document_key):
        raise ValidationError("invalid knowledge document key")
    if not title.strip() or len(title) > 300:
        raise ValidationError("invalid knowledge document title")
    if not _VERSION.fullmatch(version):
        raise ValidationError("invalid knowledge document version")


def _record(event: AuditEventInput, audit_sink: AuditSink | None) -> None:
    if audit_sink is not None:
        audit_sink(event)
    elif "audit_writer" in connections.databases:
        append_audit_event(event)


def import_markdown_knowledge(
    *,
    source: Path,
    project: Project,
    actor: User,
    document_key: str,
    title: str,
    version: str,
    effective_date: date,
    store: ObjectStore | None = None,
    scanner: MalwareScanner | None = None,
    audit_sink: AuditSink | None = None,
) -> KnowledgeDocument:
    authorized_project = project_for_action(actor, project.id, "project.edit")
    _validate_metadata(document_key, title, version)
    content, text = _read_markdown(Path(source))
    source_sha256 = hashlib.sha256(content).hexdigest()
    existing = KnowledgeDocument.objects.filter(
        project=authorized_project,
        document_key=document_key,
        version=version,
    ).first()
    if existing is not None:
        if existing.source_sha256 != source_sha256:
            raise RuntimeError("knowledge document version is immutable")
        return existing
    parsed_chunks = parse_markdown(text)

    attachment = quarantine_upload(
        actor,
        SimpleUploadedFile(source.name, content, content_type="text/plain"),
        authorized_project,
        store=store,
        audit_sink=audit_sink,
    )
    attachment = scan_attachment(
        attachment.id,
        store=store,
        scanner=scanner,
        audit_sink=audit_sink,
    )
    if attachment.status != Attachment.Status.CLEAN:
        raise RuntimeError("malware scan rejected knowledge document")

    with transaction.atomic():
        KnowledgeDocument.objects.select_for_update().filter(
            project=authorized_project,
            document_key=document_key,
            is_current=True,
        ).update(is_current=False)
        document = KnowledgeDocument.objects.create(
            project=authorized_project,
            attachment=attachment,
            document_key=document_key,
            title=title.strip(),
            version=version,
            effective_date=effective_date,
            source_sha256=source_sha256,
            classification=KnowledgeDocument.Classification.INTERNAL,
            structured_metadata={"format": "markdown"},
            is_current=True,
        )
        KnowledgeChunk.objects.bulk_create(
            [
                KnowledgeChunk(
                    document=document,
                    ordinal=chunk.ordinal,
                    heading_path=chunk.heading_path,
                    start_line=chunk.start_line,
                    end_line=chunk.end_line,
                    text=chunk.text,
                    text_sha256=chunk.text_sha256,
                )
                for chunk in parsed_chunks
            ]
        )
        _record(
            AuditEventInput(
                actor_user_id=actor.id,
                actor_channel=ActorChannel.SYSTEM,
                action="knowledge.import.completed",
                resource_type="knowledge_document",
                resource_id=document.id,
                status=EventStatus.SUCCESS,
                correlation_id=new_correlation_id(),
                metadata={
                    "project_id": str(authorized_project.id),
                    "sha256": source_sha256,
                    "object_count": len(parsed_chunks),
                },
            ),
            audit_sink,
        )
    return document
