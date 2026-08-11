from __future__ import annotations

from datetime import timedelta

import pyotp
import pytest
from apps.accounts.models import SensitiveSession, User
from apps.accounts.services import (
    create_sensitive_session,
    create_user_session,
    enroll_totp,
    require_sensitive_session,
)
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory
from django.utils import timezone

pytestmark = pytest.mark.django_db


def test_step_up_requires_owner_password_totp_and_matches_base_session(roles) -> None:
    owner = User.objects.create_user(
        email="owner@example.test", password="correct horse battery staple", role=roles["owner"]
    )
    enrollment = enroll_totp(owner)
    base = create_user_session(user=owner, fingerprint="browser-a")

    sensitive = create_sensitive_session(
        user=owner,
        base_session=base.session,
        fingerprint="browser-a",
        password="correct horse battery staple",
        totp_code=pyotp.TOTP(enrollment.secret).now(),
    )
    request = RequestFactory().get("/finance/details")
    request.user = owner
    request.fbm_session = base.session
    request.fbm_fingerprint = "browser-a"
    request.COOKIES["fbm_sensitive"] = sensitive.token

    resolved = require_sensitive_session(request)

    assert resolved.user_id == owner.id
    assert resolved.expires_at <= timezone.now() + timedelta(minutes=15)


def test_step_up_is_owner_only_and_expires(roles) -> None:
    member = User.objects.create_user(
        email="member@example.test", password="correct horse battery staple", role=roles["member"]
    )
    base = create_user_session(user=member, fingerprint="browser-a")
    with pytest.raises(PermissionDenied):
        create_sensitive_session(
            user=member,
            base_session=base.session,
            fingerprint="browser-a",
            password="correct horse battery staple",
            totp_code="000000",
        )

    owner = User.objects.create_user(
        email="owner2@example.test", password="correct horse battery staple", role=roles["owner"]
    )
    enrollment = enroll_totp(owner)
    owner_base = create_user_session(user=owner, fingerprint="browser-o")
    grant = create_sensitive_session(
        user=owner,
        base_session=owner_base.session,
        fingerprint="browser-o",
        password="correct horse battery staple",
        totp_code=pyotp.TOTP(enrollment.secret).now(),
    )
    SensitiveSession.objects.filter(pk=grant.session.pk).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    request = RequestFactory().get("/finance/details")
    request.user = owner
    request.fbm_session = owner_base.session
    request.fbm_fingerprint = "browser-o"
    request.COOKIES["fbm_sensitive"] = grant.token
    with pytest.raises(PermissionDenied):
        require_sensitive_session(request)


def test_step_up_endpoint_sets_short_lived_http_only_cookie(roles, authenticated_client) -> None:
    owner = User.objects.create_user(
        email="owner3@example.test", password="correct horse battery staple", role=roles["owner"]
    )
    enrollment = enroll_totp(owner)

    response = authenticated_client(owner).post(
        "/auth/step-up/",
        {"password": "correct horse battery staple", "code": pyotp.TOTP(enrollment.secret).now()},
    )

    assert response.status_code == 200
    assert response.json() == {"verified": True}
    cookie = response.cookies["fbm_sensitive"]
    assert cookie["httponly"] is True
    assert cookie["samesite"] == "Strict"
    assert int(cookie["max-age"]) <= 15 * 60
