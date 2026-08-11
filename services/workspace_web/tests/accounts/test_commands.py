from __future__ import annotations

import stat

import pytest
from apps.accounts.models import Role, User
from django.core.management import call_command

pytestmark = pytest.mark.django_db


def test_bootstrap_owner_reads_password_file_and_never_prints_secret(tmp_path, capsys) -> None:
    password_file = tmp_path / "owner-password"
    password_file.write_text("correct horse battery staple\n", encoding="utf-8")
    mfa_file = tmp_path / "owner-mfa.json"

    call_command(
        "bootstrap_owner",
        email="owner@example.test",
        password_file=str(password_file),
        mfa_file=str(mfa_file),
    )

    output = capsys.readouterr().out
    assert "correct horse battery staple" not in output
    assert mfa_file.read_text(encoding="utf-8") not in output
    assert stat.S_IMODE(mfa_file.stat().st_mode) == 0o600
    owner = User.objects.get(email="owner@example.test")
    assert owner.check_password("correct horse battery staple")
    assert set(Role.objects.values_list("code", flat=True)) == {
        "OWNER",
        "ADMIN",
        "AUDITOR",
        "MEMBER",
    }


def test_invite_token_file_is_private_and_secret_is_not_printed(tmp_path, roles, capsys) -> None:
    token_file = tmp_path / "invite-token"

    call_command(
        "invite_user",
        email="new@example.test",
        role=roles["member"].code,
        token_file=str(token_file),
    )

    token = token_file.read_text(encoding="utf-8")
    output = capsys.readouterr().out
    assert token not in output
    assert stat.S_IMODE(token_file.stat().st_mode) == 0o600


def test_revoke_user_access_disables_account_and_sessions(roles) -> None:
    user = User.objects.create_user(
        email="revoke@example.test", password="correct horse battery staple", role=roles["member"]
    )

    call_command("revoke_user_access", email=user.email)

    user.refresh_from_db()
    assert user.is_active is False
    assert user.access_revoked_at is not None


def test_bootstrap_owner_refuses_second_account(tmp_path, roles) -> None:
    User.objects.create_user(
        email="existing@example.test", password="correct horse battery staple", role=roles["member"]
    )
    password_file = tmp_path / "owner-password"
    password_file.write_text("correct horse battery staple", encoding="utf-8")
    mfa_file = tmp_path / "owner-mfa.json"

    with pytest.raises(Exception, match="bootstrap is only allowed"):
        call_command(
            "bootstrap_owner",
            email="owner@example.test",
            password_file=str(password_file),
            mfa_file=str(mfa_file),
        )
