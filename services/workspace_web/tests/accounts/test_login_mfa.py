from __future__ import annotations

from datetime import timedelta

import pyotp
import pytest
from apps.accounts.models import Invitation, RecoveryCode, User
from apps.accounts.services import (
    LoginThrottled,
    MfaRequired,
    accept_invitation,
    authenticate_session,
    complete_mfa_login,
    create_invitation,
    enroll_totp,
    password_login,
    verify_recovery_code,
    verify_totp,
)
from django.contrib.auth.hashers import identify_hasher
from django.core.exceptions import PermissionDenied
from django.utils import timezone

pytestmark = pytest.mark.django_db


def test_invitation_is_single_use_and_password_is_argon2(roles) -> None:
    invitation, raw_token = create_invitation(
        email="owner@example.test", role=roles["owner"], invited_by=None
    )

    user = accept_invitation(raw_token=raw_token, password="correct horse battery staple")

    assert user.email == "owner@example.test"
    assert identify_hasher(user.password).algorithm == "argon2"
    invitation.refresh_from_db()
    assert invitation.accepted_at is not None
    with pytest.raises(PermissionDenied):
        accept_invitation(raw_token=raw_token, password="another secure password")


def test_expired_invitation_is_rejected(roles) -> None:
    invitation, raw_token = create_invitation(
        email="late@example.test", role=roles["member"], invited_by=None
    )
    Invitation.objects.filter(pk=invitation.pk).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )

    with pytest.raises(PermissionDenied):
        accept_invitation(raw_token=raw_token, password="correct horse battery staple")


def test_invited_admin_receives_one_time_mfa_enrollment_over_no_store_response(
    roles, client
) -> None:
    _, raw_token = create_invitation(
        email="onboarding-admin@example.test", role=roles["admin"], invited_by=None
    )

    response = client.post(
        "/auth/invitations/accept/",
        {
            "token": raw_token,
            "password": "correct horse battery staple",
            "display_name": "Администратор",
        },
    )

    assert response.status_code == 201
    assert response["Cache-Control"] == "no-store, max-age=0"
    body = response.json()
    assert body["mfa_enrollment"]["secret"]
    assert len(body["mfa_enrollment"]["recovery_codes"]) == 10
    device = User.objects.get(email="onboarding-admin@example.test").mfa_devices.get()
    assert body["mfa_enrollment"]["secret"].encode() not in bytes(device.encrypted_secret)
    assert (
        client.post(
            "/auth/invitations/accept/",
            {"token": raw_token, "password": "another secure password"},
        ).status_code
        == 403
    )


def test_owner_password_login_requires_confirmed_totp(roles) -> None:
    user = User.objects.create_user(
        email="owner@example.test", password="correct horse battery staple", role=roles["owner"]
    )

    with pytest.raises(MfaRequired):
        password_login(
            email=user.email,
            password="correct horse battery staple",
            remote_addr="192.0.2.10",
        )


def test_confirmed_admin_completes_one_time_mfa_challenge(roles) -> None:
    user = User.objects.create_user(
        email="mfa-admin@example.test",
        password="correct horse battery staple",
        role=roles["admin"],
    )
    enrollment = enroll_totp(user)
    assert verify_totp(user, pyotp.TOTP(enrollment.secret).now()) is True

    with pytest.raises(MfaRequired) as required:
        password_login(
            email=user.email,
            password="correct horse battery staple",
            remote_addr="192.0.2.30",
            fingerprint="browser-admin",
        )
    assert required.value.challenge_token is not None

    grant = complete_mfa_login(
        challenge_token=required.value.challenge_token,
        code=pyotp.TOTP(enrollment.secret).now(),
        fingerprint="browser-admin",
    )
    assert authenticate_session(grant.token, fingerprint="browser-admin").user_id == user.id
    with pytest.raises(PermissionDenied):
        complete_mfa_login(
            challenge_token=required.value.challenge_token,
            code=pyotp.TOTP(enrollment.secret).now(),
            fingerprint="browser-admin",
        )


def test_totp_and_recovery_code_are_verified_without_plaintext_storage(roles) -> None:
    user = User.objects.create_user(
        email="admin@example.test", password="correct horse battery staple", role=roles["admin"]
    )
    enrollment = enroll_totp(user)
    code = pyotp.TOTP(enrollment.secret).now()

    assert verify_totp(user, code) is True
    device = user.mfa_devices.get()
    assert enrollment.secret.encode() not in bytes(device.encrypted_secret)
    recovery_code = enrollment.recovery_codes[0]
    assert verify_recovery_code(user, recovery_code) is True
    assert verify_recovery_code(user, recovery_code) is False
    assert RecoveryCode.objects.filter(device=device, used_at__isnull=False).count() == 1


def test_repeated_bad_passwords_are_throttled(roles, settings) -> None:
    settings.FBM_AUTH_FAILURE_LIMIT = 3
    User.objects.create_user(
        email="member@example.test", password="correct horse battery staple", role=roles["member"]
    )

    for _ in range(3):
        with pytest.raises(PermissionDenied):
            password_login(
                email="member@example.test", password="wrong password", remote_addr="192.0.2.11"
            )

    with pytest.raises(LoginThrottled):
        password_login(
            email="member@example.test",
            password="correct horse battery staple",
            remote_addr="192.0.2.11",
        )
