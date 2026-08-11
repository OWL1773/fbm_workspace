from __future__ import annotations

import io
import zipfile

import pytest
from apps.accounts.models import User
from apps.audit.writer import AuditEventInput
from apps.files.services import authorized_download, quarantine_upload, scan_attachment
from apps.security_center.models import SecurityAlert
from apps.workspace.models import Client, Project
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile

pytestmark = pytest.mark.django_db


class MemoryObjectStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, content: bytes, content_type: str) -> None:
        self.objects[key] = content

    def get(self, key: str) -> bytes:
        return self.objects[key]

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)


class CleanScanner:
    def scan(self, content: bytes) -> tuple[bool, str]:
        return True, "OK"


class InfectedScanner:
    def scan(self, content: bytes) -> tuple[bool, str]:
        return False, "stream: Win.Test.EICAR_HDB-1 FOUND"


class RawUpload:
    name = "../../secret.txt"
    content_type = "text/plain"
    size = 4

    def read(self, size: int = -1) -> bytes:
        return b"safe"[:size]


def _project(roles):
    owner = User.objects.create_user(email="owner@example.test", role=roles["owner"])
    project = Project.objects.create(
        client=Client.objects.create(name="Клиент", slug="files-client"),
        name="Файлы",
        code="FILES",
        created_by=owner,
    )
    return owner, project


def _ooxml_bytes(kind: str) -> bytes:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("[Content_Types].xml", "<Types />")
        bundle.writestr("_rels/.rels", "<Relationships />")
        if kind == "word":
            bundle.writestr("word/document.xml", "<w:document />")
        elif kind == "sheet":
            bundle.writestr("xl/workbook.xml", "<workbook />")
        else:
            raise AssertionError("unsupported synthetic OOXML kind")
    return archive.getvalue()


def _legacy_doc_bytes() -> bytes:
    return b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + (b"\x00" * 504) + "WordDocument".encode(
        "utf-16le"
    )


def test_traversal_mime_spoof_and_oversize_are_rejected(roles, settings) -> None:
    owner, project = _project(roles)
    store = MemoryObjectStore()
    with pytest.raises(ValidationError):
        quarantine_upload(
            owner,
            RawUpload(),
            project,
            store=store,
        )
    with pytest.raises(ValidationError):
        quarantine_upload(
            owner,
            SimpleUploadedFile("report.pdf", b"MZ-not-a-pdf", content_type="application/pdf"),
            project,
            store=store,
        )
    settings.FBM_UPLOAD_MAX_BYTES = 4
    with pytest.raises(ValidationError):
        quarantine_upload(
            owner,
            SimpleUploadedFile("large.txt", b"12345", content_type="text/plain"),
            project,
            store=store,
        )
    assert store.objects == {}


def test_zip_bomb_ratio_is_rejected(roles, settings) -> None:
    owner, project = _project(roles)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("large.txt", b"A" * 100_000)
    settings.FBM_ZIP_MAX_COMPRESSION_RATIO = 10

    with pytest.raises(ValidationError, match="archive"):
        quarantine_upload(
            owner,
            SimpleUploadedFile("archive.zip", archive.getvalue(), content_type="application/zip"),
            project,
            store=MemoryObjectStore(),
        )


@pytest.mark.parametrize(
    ("filename", "declared_mime", "content", "expected_mime"),
    [
        (
            "agreement.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            _ooxml_bytes("word"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            "estimate.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            _ooxml_bytes("sheet"),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
        ("legacy.doc", "application/msword", _legacy_doc_bytes(), "application/msword"),
    ],
)
def test_contract_office_formats_are_detected_from_structure(
    roles, filename, declared_mime, content, expected_mime
) -> None:
    owner, project = _project(roles)
    attachment = quarantine_upload(
        owner,
        SimpleUploadedFile(filename, content, content_type=declared_mime),
        project,
        store=MemoryObjectStore(),
    )

    assert attachment.detected_mime == expected_mime


@pytest.mark.parametrize(
    ("filename", "declared_mime", "content"),
    [
        (
            "renamed.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            _ooxml_bytes("sheet"),
        ),
        (
            "renamed.doc",
            "application/msword",
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + (b"\x00" * 1024),
        ),
    ],
)
def test_renamed_office_files_are_rejected(roles, filename, declared_mime, content) -> None:
    owner, project = _project(roles)

    with pytest.raises(ValidationError, match="MIME"):
        quarantine_upload(
            owner,
            SimpleUploadedFile(filename, content, content_type=declared_mime),
            project,
            store=MemoryObjectStore(),
        )


def test_quarantined_file_cannot_download_until_clean_scan(roles) -> None:
    owner, project = _project(roles)
    outsider = User.objects.create_user(email="outside@example.test", role=roles["member"])
    store = MemoryObjectStore()
    upload = SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")

    attachment = quarantine_upload(owner, upload, project, store=store)

    assert attachment.status == "QUARANTINED"
    with pytest.raises(PermissionDenied):
        authorized_download(owner, attachment.id, store=store)
    scan_attachment(attachment.id, store=store, scanner=CleanScanner())
    assert authorized_download(owner, attachment.id, store=store).content == b"hello"
    with pytest.raises(PermissionDenied):
        authorized_download(outsider, attachment.id, store=store)


def test_file_lifecycle_is_audited_and_malware_creates_alert(
    roles, django_capture_on_commit_callbacks
) -> None:
    owner, project = _project(roles)
    store = MemoryObjectStore()
    events: list[AuditEventInput] = []
    first = quarantine_upload(
        owner,
        SimpleUploadedFile("clean.txt", b"clean", content_type="text/plain"),
        project,
        store=store,
        audit_sink=events.append,
    )
    scan_attachment(first.id, store=store, scanner=CleanScanner(), audit_sink=events.append)
    authorized_download(owner, first.id, store=store, audit_sink=events.append)
    second = quarantine_upload(
        owner,
        SimpleUploadedFile("blocked.txt", b"blocked", content_type="text/plain"),
        project,
        store=store,
        audit_sink=events.append,
    )
    with django_capture_on_commit_callbacks(execute=True):
        scan_attachment(
            second.id,
            store=store,
            scanner=InfectedScanner(),
            audit_sink=events.append,
        )

    assert [event.action for event in events] == [
        "file.upload.quarantined",
        "file.scan.clean",
        "file.downloaded",
        "file.upload.quarantined",
        "file.malware_detected",
    ]
    assert events[0].actor_channel == "WEB"
    assert events[1].actor_channel == "WORKER"
    assert events[-1].actor_channel == "WORKER"
    assert SecurityAlert.objects.filter(
        rule_code="MALWARE", correlation_id=events[-1].correlation_id
    ).exists()
    assert second.object_key not in store.objects


def test_malware_object_remains_quarantined_when_audit_write_fails(roles) -> None:
    owner, project = _project(roles)
    store = MemoryObjectStore()
    attachment = quarantine_upload(
        owner,
        SimpleUploadedFile("blocked.txt", b"blocked", content_type="text/plain"),
        project,
        store=store,
    )

    def fail_audit(event: AuditEventInput) -> None:
        raise RuntimeError("synthetic audit outage")

    with pytest.raises(RuntimeError, match="audit outage"):
        scan_attachment(
            attachment.id,
            store=store,
            scanner=InfectedScanner(),
            audit_sink=fail_audit,
        )

    attachment.refresh_from_db()
    assert attachment.status == "QUARANTINED"
    assert attachment.object_key in store.objects
