from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.services import revoke_all_sessions


class Command(BaseCommand):
    help = "Atomically disable a user and revoke all sessions"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", required=True)

    def handle(self, *args: object, **options: str) -> None:
        try:
            user = User.objects.get(email=options["email"].lower())
        except User.DoesNotExist as exc:
            raise CommandError("unknown user") from exc
        user.is_active = False
        user.access_revoked_at = timezone.now()
        user.save(update_fields=("is_active", "access_revoked_at"))
        revoke_all_sessions(user)
        self.stdout.write(self.style.SUCCESS("User access revoked"))
