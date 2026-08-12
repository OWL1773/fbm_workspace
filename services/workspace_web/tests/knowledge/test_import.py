from __future__ import annotations

from datetime import date

import pytest
from django.core.exceptions import ValidationError

pytestmark = pytest.mark.django_db


class MemoryObjectStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, content: bytes, content_type: str) -> None:
        assert content_type == "text/plain"
        self.objects[key] = content

    def get(self, key: str) -> bytes:
        return self.objects[key]

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)


class CleanScanner:
    def scan(self, content: bytes) -> tuple[bool, str]:
        assert content.startswith(b"# Synthetic policy")
        return True, "stream: OK"


class RejectedScanner:
    def scan(self, content: bytes) -> tuple[bool, str]:
        del content
        return False, "stream: Synthetic.Test FOUND"


def _target(roles):
    from apps.accounts.models import User
    from apps.workspace.models import Client, Project

    owner = User.objects.create_user(email="knowledge-owner@example.test", role=roles["owner"])
    project = Project.objects.create(
        client=Client.objects.create(name="Internal", slug="knowledge-internal"),
        name="Analytics",
        code="KNOWLEDGE",
        created_by=owner,
    )
    return owner, project


def _source(tmp_path, *, suffix: str = ""):
    path = tmp_path / "synthetic-policy.md"
    path.write_text(
        "# Synthetic policy\n"
        "Version 1.0\n"
        "\n"
        "## Main principle\n"
        "Recall-first gate.\n"
        "\n"
        "### UTF-8 invariant\n"
        f"Use lengthUTF8 for Cyrillic.{suffix}\n",
        encoding="utf-8",
    )
    return path


def _knowledge_importer():
    try:
        from apps.knowledge.importer import import_markdown_knowledge
    except ModuleNotFoundError:
        pytest.fail("knowledge importer is not implemented")
    return import_markdown_knowledge


def test_markdown_import_preserves_heading_paths_and_source_lines(roles, tmp_path) -> None:
    owner, project = _target(roles)
    store = MemoryObjectStore()

    document = _knowledge_importer()(
        source=_source(tmp_path),
        project=project,
        actor=owner,
        document_key="synthetic-language-gate",
        title="Synthetic language gate",
        version="1.0",
        effective_date=date(2026, 7, 1),
        store=store,
        scanner=CleanScanner(),
        audit_sink=lambda event: None,
    )

    assert document.is_current is True
    assert document.attachment.status == "CLEAN"
    assert document.source_sha256 == document.attachment.sha256
    chunks = list(document.chunks.order_by("ordinal"))
    assert [(item.heading_path, item.start_line, item.end_line) for item in chunks] == [
        ("Synthetic policy", 1, 3),
        ("Synthetic policy / Main principle", 4, 6),
        ("Synthetic policy / Main principle / UTF-8 invariant", 7, 8),
    ]
    assert chunks[-1].text == "### UTF-8 invariant\nUse lengthUTF8 for Cyrillic."
    assert list(store.objects.values()) == [_source(tmp_path).read_bytes()]


def test_markdown_import_is_immutable_idempotent_and_activates_new_version(
    roles, tmp_path
) -> None:
    from apps.files.models import Attachment

    owner, project = _target(roles)
    store = MemoryObjectStore()
    importer = _knowledge_importer()
    source = _source(tmp_path)
    arguments = {
        "source": source,
        "project": project,
        "actor": owner,
        "document_key": "synthetic-language-gate",
        "title": "Synthetic language gate",
        "version": "1.0",
        "effective_date": date(2026, 7, 1),
        "store": store,
        "scanner": CleanScanner(),
        "audit_sink": lambda event: None,
    }

    first = importer(**arguments)
    repeated = importer(**arguments)

    assert repeated.id == first.id
    assert Attachment.objects.count() == 1
    assert len(store.objects) == 1

    _source(tmp_path, suffix=" Changed under the same version.")
    with pytest.raises(RuntimeError, match="immutable"):
        importer(**arguments)
    assert Attachment.objects.count() == 1

    new_version = importer(
        **{
            **arguments,
            "version": "1.1",
            "effective_date": date(2026, 8, 12),
        }
    )
    first.refresh_from_db()
    assert first.is_current is False
    assert new_version.is_current is True
    assert Attachment.objects.count() == 2


def test_markdown_import_never_publishes_rejected_content(roles, tmp_path) -> None:
    from apps.files.models import Attachment

    owner, project = _target(roles)

    with pytest.raises(RuntimeError, match="malware"):
        _knowledge_importer()(
            source=_source(tmp_path),
            project=project,
            actor=owner,
            document_key="synthetic-language-gate",
            title="Synthetic language gate",
            version="1.0",
            effective_date=date(2026, 7, 1),
            store=MemoryObjectStore(),
            scanner=RejectedScanner(),
            audit_sink=lambda event: None,
        )

    from apps.knowledge.models import KnowledgeDocument

    assert KnowledgeDocument.objects.count() == 0
    assert Attachment.objects.get().status == Attachment.Status.REJECTED


def test_markdown_import_rejects_symlinks(roles, tmp_path) -> None:
    owner, project = _target(roles)
    source = _source(tmp_path)
    link = tmp_path / "linked-policy.md"
    link.symlink_to(source)

    with pytest.raises(ValidationError, match="regular Markdown"):
        _knowledge_importer()(
            source=link,
            project=project,
            actor=owner,
            document_key="synthetic-language-gate",
            title="Synthetic language gate",
            version="1.0",
            effective_date=date(2026, 7, 1),
            store=MemoryObjectStore(),
            scanner=CleanScanner(),
            audit_sink=lambda event: None,
        )
