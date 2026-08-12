from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.accounts.models import User
from apps.knowledge.importer import import_markdown_knowledge
from apps.workspace.models import Project


class Command(BaseCommand):
    help = "Import a private Markdown knowledge document through quarantine"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("source", type=Path)
        parser.add_argument("--project-code", required=True)
        parser.add_argument("--actor", required=True)
        parser.add_argument("--document-key", required=True)
        parser.add_argument("--title", required=True)
        parser.add_argument("--document-version", required=True)
        parser.add_argument("--effective-date", required=True)

    def handle(self, *args: object, **options: Any) -> None:
        del args
        try:
            project = Project.objects.get(code=options["project_code"])
            actor = User.objects.get(
                email__iexact=options["actor"],
                is_active=True,
                access_revoked_at__isnull=True,
            )
            effective_date = date.fromisoformat(options["effective_date"])
            document = import_markdown_knowledge(
                source=options["source"],
                project=project,
                actor=actor,
                document_key=options["document_key"],
                title=options["title"],
                version=options["document_version"],
                effective_date=effective_date,
            )
        except (
            Project.DoesNotExist,
            User.DoesNotExist,
            PermissionDenied,
            ValidationError,
            RuntimeError,
            ValueError,
        ) as exc:
            raise CommandError("knowledge import failed") from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Knowledge imported: {document.document_key} v{document.version}; "
                f"chunks={document.chunks.count()}"
            )
        )
