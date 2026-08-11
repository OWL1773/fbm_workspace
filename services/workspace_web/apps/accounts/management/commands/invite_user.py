from __future__ import annotations

import os

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.accounts.models import Role, User
from apps.accounts.services import create_invitation


class Command(BaseCommand):
    help = "Create an invitation; the raw token is written only to the requested file"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", required=True)
        parser.add_argument("--role", required=True)
        parser.add_argument("--token-file", required=True)
        parser.add_argument("--inviter-email")

    def handle(self, *args: object, **options: str) -> None:
        try:
            role = Role.objects.get(code=options["role"])
            inviter = (
                User.objects.get(email=options["inviter_email"])
                if options.get("inviter_email")
                else None
            )
        except (Role.DoesNotExist, User.DoesNotExist) as exc:
            raise CommandError("unknown role or inviter") from exc
        _, raw_token = create_invitation(email=options["email"], role=role, invited_by=inviter)
        token_path = options["token_file"]
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(token_path, flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as token_file:
            token_file.write(raw_token)
        self.stdout.write(
            self.style.SUCCESS("Invitation created; token written to the requested file")
        )
