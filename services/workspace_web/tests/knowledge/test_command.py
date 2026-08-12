from __future__ import annotations

from datetime import date
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

pytestmark = pytest.mark.django_db


def test_import_command_resolves_project_and_actor_without_echoing_source(
    roles, tmp_path, monkeypatch
) -> None:
    from apps.accounts.models import User
    from apps.workspace.models import Client, Project

    owner = User.objects.create_user(email="command-owner@example.test", role=roles["owner"])
    Project.objects.create(
        client=Client.objects.create(name="Internal", slug="command-knowledge"),
        name="Analytics",
        code="ANALYTICS-COMMAND",
        created_by=owner,
    )
    source = tmp_path / "private-source.md"
    source.write_text("# Secret source\nPrivate source body.", encoding="utf-8")
    received: dict[str, object] = {}

    class ChunkManager:
        @staticmethod
        def count() -> int:
            return 7

    def fake_import(**kwargs):
        received.update(kwargs)
        return SimpleNamespace(
            document_key=kwargs["document_key"],
            version=kwargs["version"],
            chunks=ChunkManager(),
        )

    monkeypatch.setattr(
        "apps.knowledge.management.commands.import_markdown_knowledge."
        "import_markdown_knowledge",
        fake_import,
    )
    output = StringIO()

    call_command(
        "import_markdown_knowledge",
        str(source),
        "--project-code",
        "ANALYTICS-COMMAND",
        "--actor",
        owner.email,
        "--document-key",
        "ru-language-gate",
        "--title",
        "Правила language gate для признаков русскоязычности",
        "--document-version",
        "1.0",
        "--effective-date",
        "2026-07-01",
        stdout=output,
    )

    assert received["source"] == Path(source)
    assert received["project"].code == "ANALYTICS-COMMAND"
    assert received["actor"] == owner
    assert received["effective_date"] == date(2026, 7, 1)
    assert output.getvalue().strip() == "Knowledge imported: ru-language-gate v1.0; chunks=7"
    assert str(source) not in output.getvalue()
    assert "Private source body" not in output.getvalue()


def test_import_command_uses_opaque_errors(roles, tmp_path) -> None:
    source = tmp_path / "private-source.md"
    source.write_text("# Private source", encoding="utf-8")

    with pytest.raises(CommandError) as caught:
        call_command(
            "import_markdown_knowledge",
            str(source),
            "--project-code",
            "MISSING-PROJECT",
            "--actor",
            "missing-person@example.test",
            "--document-key",
            "ru-language-gate",
            "--title",
            "Правила language gate",
            "--document-version",
            "1.0",
            "--effective-date",
            "2026-07-01",
        )

    message = str(caught.value)
    assert message == "knowledge import failed"
    assert str(source) not in message
    assert "missing-person" not in message
