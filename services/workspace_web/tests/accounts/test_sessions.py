from __future__ import annotations

from datetime import timedelta

import pytest
from apps.accounts.models import User, UserSession
from apps.accounts.services import authenticate_session, create_user_session, revoke_all_sessions
from django.core.exceptions import PermissionDenied
from django.utils import timezone

pytestmark = pytest.mark.django_db


def test_server_session_is_bound_to_fingerprint_and_can_be_revoked(roles) -> None:
    user = User.objects.create_user(
        email="member@example.test", password="correct horse battery staple", role=roles["member"]
    )
    grant = create_user_session(user=user, fingerprint="browser-a")

    assert authenticate_session(grant.token, fingerprint="browser-a").user_id == user.id
    with pytest.raises(PermissionDenied):
        authenticate_session(grant.token, fingerprint="browser-b")

    revoke_all_sessions(user)
    with pytest.raises(PermissionDenied):
        authenticate_session(grant.token, fingerprint="browser-a")


def test_idle_and_absolute_deadlines_are_enforced(roles) -> None:
    user = User.objects.create_user(
        email="member2@example.test", password="correct horse battery staple", role=roles["member"]
    )
    idle_grant = create_user_session(user=user, fingerprint="browser-a")
    UserSession.objects.filter(pk=idle_grant.session.id).update(
        idle_expires_at=timezone.now() - timedelta(seconds=1)
    )
    with pytest.raises(PermissionDenied):
        authenticate_session(idle_grant.token, fingerprint="browser-a")

    absolute_grant = create_user_session(user=user, fingerprint="browser-a")
    UserSession.objects.filter(pk=absolute_grant.session.id).update(
        absolute_expires_at=timezone.now() - timedelta(seconds=1)
    )
    with pytest.raises(PermissionDenied):
        authenticate_session(absolute_grant.token, fingerprint="browser-a")
