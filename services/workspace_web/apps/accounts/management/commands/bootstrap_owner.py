from __future__ import annotations

import json
import os
from pathlib import Path

from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from apps.accounts.models import Permission, Role, User
from apps.accounts.services import enroll_totp


class Command(BaseCommand):
    help = "Create the first OWNER account without printing credentials"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", required=True)
        parser.add_argument("--password-file", required=True)
        parser.add_argument("--mfa-file", required=True)

    @transaction.atomic
    def handle(self, *args: object, **options: str) -> None:
        if User.objects.exists():
            raise CommandError("bootstrap is only allowed before the first account")
        password = Path(options["password_file"]).read_text(encoding="utf-8").rstrip("\r\n")
        validate_password(password)
        roles = {
            code: Role.objects.update_or_create(
                code=code,
                defaults={"name": name, "rank": rank},
            )[0]
            for code, name, rank in (
                ("OWNER", "Владелец", 100),
                ("ADMIN", "Администратор", 80),
                ("AUDITOR", "Аудитор", 60),
                ("MEMBER", "Участник", 20),
            )
        }
        required = {
            code: Permission.objects.get_or_create(
                codename=code, defaults={"description": code}
            )[0]
            for code in (
                "project.view",
                "project.edit",
                "finance.summary",
                "finance.detail",
                "dataset.metadata",
                "dataset.preview",
                "dataset.query",
                "dataset.export",
                "export.approve",
            )
        }
        roles["OWNER"].permissions.set(required.values())
        roles["ADMIN"].permissions.set(
            (
                required["project.view"],
                required["project.edit"],
                required["finance.summary"],
                required["dataset.metadata"],
                required["dataset.preview"],
                required["dataset.query"],
                required["dataset.export"],
            )
        )
        roles["AUDITOR"].permissions.clear()
        roles["MEMBER"].permissions.set(
            (
                required["project.view"],
                required["finance.summary"],
                required["dataset.metadata"],
                required["dataset.preview"],
                required["dataset.query"],
                required["dataset.export"],
            )
        )
        owner = roles["OWNER"]
        user = User.objects.create_user(email=options["email"], password=password, role=owner)
        enrollment = enroll_totp(user)
        payload = json.dumps(
            {
                "provisioning_uri": enrollment.provisioning_uri,
                "secret": enrollment.secret,
                "recovery_codes": enrollment.recovery_codes,
            },
            ensure_ascii=False,
            indent=2,
        )
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(options["mfa_file"], flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as mfa_file:
            mfa_file.write(payload)
        self.stdout.write(
            self.style.SUCCESS("OWNER account and private MFA enrollment file created")
        )
