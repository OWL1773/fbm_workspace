from __future__ import annotations

from collections.abc import Callable
from pathlib import PurePosixPath
from typing import NoReturn

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections, transaction
from django.utils import timezone
from fbm_common.correlation import new_correlation_id

from apps.accounts.models import User
from apps.audit.writer import ActorChannel, AuditEventInput, EventStatus, append_audit_event
from apps.files.models import Attachment
from apps.files.services import MalwareScanner, ObjectStore, quarantine_upload, scan_attachment
from apps.workspace.models import Project
from apps.workspace.services.projects import project_for_action

from .manifest import LoadedManifest, ManifestDocument
from .models import (
    Contract,
    ContractChunk,
    ContractDocument,
    ContractImportRun,
    ContractSourceAlias,
)

AuditSink = Callable[[AuditEventInput], object]


def _mime_for(source_file: str) -> str:
    suffix = PurePosixPath(source_file).suffix.casefold()
    mime_types = {
        ".pdf": "application/pdf",
        ".doc": "application/msword",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
    try:
        return mime_types[suffix]
    except KeyError as exc:
        raise RuntimeError("unsupported manifest document type") from exc


def _original_name(document: ManifestDocument) -> str:
    nested_name = document.aliases[0].source_path.split("!/")[-1]
    name = PurePosixPath(nested_name).name
    if not name or len(name) > 255:
        raise RuntimeError("invalid manifest document name")
    return name


def _record(event: AuditEventInput, sink: AuditSink | None) -> None:
    if sink is not None:
        sink(event)
    elif "audit_writer" in connections.databases:
        append_audit_event(event)


def _finish_failed(run: ContractImportRun, error_code: str) -> NoReturn:
    run.status = ContractImportRun.Status.FAILED
    run.error_code = error_code
    run.finished_at = timezone.now()
    run.save(update_fields=("status", "error_code", "finished_at"))
    if error_code == "SCAN_REJECTED":
        raise RuntimeError("malware scan rejected contract document")
    raise RuntimeError("contract import failed")


def _upsert_contract(project: Project, document: ManifestDocument) -> Contract:
    card = document.contract
    contract = (
        Contract.objects.select_for_update()
        .filter(project=project, family_key=card.family_key)
        .first()
    )
    if contract is None:
        contract = Contract(project=project, family_key=card.family_key, title=card.title)
    contract.title = card.title
    contract.normalized_number = card.normalized_number
    contract.counterparty = card.counterparty
    contract.our_legal_entities = card.our_legal_entities
    contract.signed_on = card.signed_on
    contract.valid_from = card.valid_from
    contract.valid_until = card.valid_until
    contract.status = card.status
    contract.subject = card.subject
    contract.total_amount = card.total_amount
    contract.currency = card.currency
    contract.key_terms = card.key_terms
    contract.risks = card.risks
    contract.save()
    return contract


@transaction.atomic
def _publish_document(
    *,
    project: Project,
    attachment: Attachment,
    document: ManifestDocument,
    loaded: LoadedManifest,
) -> ContractDocument:
    contract = _upsert_contract(project, document)
    contract_document = ContractDocument.objects.create(
        project=project,
        contract=contract,
        attachment=attachment,
        title=document.title,
        kind=document.kind,
        document_date=document.document_date,
        sha256=document.sha256,
        version_label=document.version_label,
        extraction_method=document.extraction_method,
        extraction_status=document.extraction_status,
        extraction_quality=document.extraction_quality,
        locator_count=len(document.locators),
        structured_metadata=document.structured_metadata,
        mcp_visible=not bool(document.restricted_reason),
        restricted_reason=document.restricted_reason,
    )
    ContractSourceAlias.objects.bulk_create(
        [
            ContractSourceAlias(
                document=contract_document,
                source_path=alias.source_path,
                archive_sha256=loaded.manifest.archive_sha256,
            )
            for alias in document.aliases
        ]
    )
    ContractChunk.objects.bulk_create(
        [
            ContractChunk(
                document=contract_document,
                locator_type=locator.locator_type,
                locator=locator.locator,
                ordinal=locator.ordinal,
                text=loaded.resolve(locator.text_file).read_text(encoding="utf-8"),
                text_sha256=locator.text_sha256,
                is_restricted=locator.is_restricted,
                restricted_reason=locator.restricted_reason,
            )
            for locator in document.locators
        ]
    )
    return contract_document


def import_contract_manifest(
    loaded: LoadedManifest,
    *,
    project: Project,
    actor: User,
    store: ObjectStore | None = None,
    scanner: MalwareScanner | None = None,
    audit_sink: AuditSink | None = None,
) -> ContractImportRun:
    authorized_project = project_for_action(actor, project.id, "project.edit")
    existing = ContractImportRun.objects.filter(
        project=authorized_project, manifest_sha256=loaded.manifest_sha256
    ).first()
    if existing is not None:
        if existing.status == ContractImportRun.Status.COMPLETED:
            return existing
        raise RuntimeError("contract import manifest was not completed")
    run = ContractImportRun.objects.create(
        project=authorized_project,
        initiated_by=actor,
        archive_sha256=loaded.manifest.archive_sha256,
        manifest_sha256=loaded.manifest_sha256,
        expected_documents=loaded.manifest.expected_documents,
        expected_aliases=loaded.manifest.expected_aliases,
    )
    imported_documents = 0
    imported_aliases = 0
    try:
        for manifest_document in loaded.manifest.documents:
            existing_document = ContractDocument.objects.filter(
                project=authorized_project, sha256=manifest_document.sha256
            ).first()
            if existing_document is not None:
                if existing_document.attachment.status != Attachment.Status.CLEAN:
                    _finish_failed(run, "EXISTING_ATTACHMENT_NOT_CLEAN")
                imported_documents += 1
                imported_aliases += existing_document.source_aliases.count()
                continue
            content = loaded.resolve(manifest_document.source_file).read_bytes()
            upload = SimpleUploadedFile(
                _original_name(manifest_document),
                content,
                content_type=_mime_for(manifest_document.source_file),
            )
            attachment = quarantine_upload(
                actor,
                upload,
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
                _finish_failed(run, "SCAN_REJECTED")
            _publish_document(
                project=authorized_project,
                attachment=attachment,
                document=manifest_document,
                loaded=loaded,
            )
            imported_documents += 1
            imported_aliases += len(manifest_document.aliases)
    except RuntimeError:
        if run.status != ContractImportRun.Status.FAILED:
            _finish_failed(run, "IMPORT_RUNTIME_ERROR")
        raise
    except Exception:
        _finish_failed(run, "IMPORT_ERROR")
    if (
        imported_documents != run.expected_documents
        or imported_aliases != run.expected_aliases
    ):
        _finish_failed(run, "COUNT_MISMATCH")
    run.imported_documents = imported_documents
    run.imported_aliases = imported_aliases
    run.status = ContractImportRun.Status.COMPLETED
    run.finished_at = timezone.now()
    run.save(
        update_fields=(
            "imported_documents",
            "imported_aliases",
            "status",
            "finished_at",
        )
    )
    _record(
        AuditEventInput(
            actor_user_id=actor.id,
            actor_channel=ActorChannel.WEB,
            action="contract.import.completed",
            resource_type="contract_import",
            resource_id=run.id,
            status=EventStatus.SUCCESS,
            correlation_id=new_correlation_id(),
            metadata={
                "project_id": str(authorized_project.id),
                "documents": imported_documents,
                "aliases": imported_aliases,
                "archive_sha256": loaded.manifest.archive_sha256,
            },
        ),
        audit_sink,
    )
    return run

