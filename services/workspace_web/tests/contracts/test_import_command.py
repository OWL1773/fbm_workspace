from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from apps.accounts.models import User
from apps.contracts.importer import import_contract_manifest
from apps.contracts.manifest import load_manifest
from apps.contracts.models import (
    Contract,
    ContractChunk,
    ContractDocument,
    ContractImportRun,
    ContractSourceAlias,
)
from apps.files.models import Attachment
from apps.workspace.models import Client, Project

pytestmark = pytest.mark.django_db


class MemoryObjectStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, content: bytes, content_type: str) -> None:
        del content_type
        self.objects[key] = content

    def get(self, key: str) -> bytes:
        return self.objects[key]

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)


class CleanScanner:
    def scan(self, content: bytes) -> tuple[bool, str]:
        del content
        return True, "stream: OK"


class RejectedScanner:
    def scan(self, content: bytes) -> tuple[bool, str]:
        del content
        return False, "stream: Synthetic.Test FOUND"


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _bundle(root: Path) -> Path:
    (root / "objects").mkdir()
    (root / "text").mkdir()
    archive = b"synthetic archive"
    original = b"%PDF-synthetic contract"
    locator = "Исполнитель оказывает синтетические услуги."
    (root / "archive.zip").write_bytes(archive)
    (root / "objects" / "document.pdf").write_bytes(original)
    (root / "text" / "page-1.txt").write_text(locator, encoding="utf-8")
    payload = {
        "schema_version": "contract-import-v1",
        "generated_at": "2026-08-11T10:00:00Z",
        "archive_path": "archive.zip",
        "archive_sha256": _sha256(archive),
        "expected_documents": 1,
        "expected_aliases": 2,
        "documents": [
            {
                "sha256": _sha256(original),
                "source_file": "objects/document.pdf",
                "title": "Договор SYN-1",
                "kind": "CONTRACT",
                "document_date": "2026-08-10",
                "version_label": "Подписан",
                "extraction_method": "TEXT",
                "extraction_status": "READY",
                "extraction_quality": "0.990",
                "restricted_reason": "",
                "contract": {
                    "family_key": "SYN-1",
                    "title": "Синтетический договор",
                    "normalized_number": "SYN-1",
                    "counterparty": "ООО Контрагент",
                    "our_legal_entities": ["ООО ФБМ"],
                    "signed_on": "2026-08-10",
                    "valid_from": "2026-08-10",
                    "valid_until": "2026-12-31",
                    "status": "ACTIVE",
                    "subject": "Синтетические услуги",
                    "total_amount": "1000.00",
                    "currency": "RUB",
                    "key_terms": {"payment_terms": "После акта"},
                    "risks": ["Синтетический риск"],
                },
                "structured_metadata": {"payment_terms": "После акта"},
                "aliases": [
                    {"source_path": "2024-2026/SYN-1/договор.pdf"},
                    {"source_path": "2024-2026/SYN-1/копия.pdf"},
                ],
                "locators": [
                    {
                        "locator_type": "PAGE",
                        "locator": "1",
                        "ordinal": 1,
                        "text_file": "text/page-1.txt",
                        "text_sha256": _sha256(locator.encode()),
                        "is_restricted": False,
                        "restricted_reason": "",
                    }
                ],
            }
        ],
    }
    path = root / "contract-import-v1.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _target(roles):
    owner = User.objects.create_user(email="import-owner@example.test", role=roles["owner"])
    project = Project.objects.create(
        client=Client.objects.create(name="Внутренние проекты", slug="contract-imports"),
        name="Договоры",
        code="CONTRACTS",
        created_by=owner,
    )
    return owner, project


def test_import_is_clean_complete_and_idempotent_with_all_aliases(roles, tmp_path) -> None:
    owner, project = _target(roles)
    loaded = load_manifest(_bundle(tmp_path))
    store = MemoryObjectStore()
    events = []

    first = import_contract_manifest(
        loaded,
        project=project,
        actor=owner,
        store=store,
        scanner=CleanScanner(),
        audit_sink=events.append,
    )
    second = import_contract_manifest(
        loaded,
        project=project,
        actor=owner,
        store=store,
        scanner=CleanScanner(),
        audit_sink=events.append,
    )

    assert first.id == second.id
    assert first.status == ContractImportRun.Status.COMPLETED
    assert first.imported_documents == 1
    assert first.imported_aliases == 2
    assert Contract.objects.get().family_key == "SYN-1"
    document = ContractDocument.objects.get()
    assert document.attachment.status == Attachment.Status.CLEAN
    assert document.locator_count == 1
    assert ContractChunk.objects.get().text.startswith("Исполнитель")
    assert ContractSourceAlias.objects.count() == 2
    assert Attachment.objects.count() == 1
    assert len(store.objects) == 1
    assert [event.action for event in events] == [
        "file.upload.quarantined",
        "file.scan.clean",
        "contract.import.completed",
    ]


def test_rejected_scan_does_not_publish_contract_text(roles, tmp_path) -> None:
    owner, project = _target(roles)
    loaded = load_manifest(_bundle(tmp_path))
    store = MemoryObjectStore()

    with pytest.raises(RuntimeError, match="malware scan"):
        import_contract_manifest(
            loaded,
            project=project,
            actor=owner,
            store=store,
            scanner=RejectedScanner(),
            audit_sink=lambda event: None,
        )

    run = ContractImportRun.objects.get()
    assert run.status == ContractImportRun.Status.FAILED
    assert run.error_code == "SCAN_REJECTED"
    assert ContractDocument.objects.count() == 0
    assert ContractChunk.objects.count() == 0
    assert Attachment.objects.get().status == Attachment.Status.REJECTED
