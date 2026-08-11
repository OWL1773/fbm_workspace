from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.accounts.models import User
from apps.contracts.importer import import_contract_manifest
from apps.contracts.manifest import ManifestIntegrityError, load_manifest
from apps.workspace.models import Project


class Command(BaseCommand):
    help = "Import a validated private contract manifest through quarantine"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("manifest", type=Path)
        parser.add_argument("--project-code", required=True)
        parser.add_argument("--actor", required=True)

    def handle(self, *args: object, **options: Any) -> None:
        del args
        try:
            project = Project.objects.get(code=options["project_code"])
            actor = User.objects.get(
                email__iexact=options["actor"],
                is_active=True,
                access_revoked_at__isnull=True,
            )
            loaded = load_manifest(options["manifest"])
            run = import_contract_manifest(loaded, project=project, actor=actor)
        except (
            Project.DoesNotExist,
            User.DoesNotExist,
            ManifestIntegrityError,
            RuntimeError,
        ) as exc:
            raise CommandError("contract import failed") from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {run.imported_documents} documents and {run.imported_aliases} aliases"
            )
        )
