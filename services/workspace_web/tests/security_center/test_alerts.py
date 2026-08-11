from __future__ import annotations

from uuid import uuid4

import pytest
from apps.accounts.models import ProjectPermission, User
from apps.accounts.services import create_user_session
from apps.audit.writer import ActorChannel, AuditEventInput, EventStatus
from apps.security_center.rules import activate_emergency_lock, evaluate_security_rules
from django.core.exceptions import PermissionDenied
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_finance_probe_creates_redacted_high_alert(roles) -> None:
    member = User.objects.create_user(email="member@example.test", role=roles["member"])
    event = AuditEventInput(
        actor_user_id=member.id,
        actor_channel=ActorChannel.MCP,
        action="finance.differential_probe",
        resource_type="product_cost",
        status=EventStatus.DENIED,
        correlation_id=uuid4(),
        metadata={"salary": 350_000, "compensation": 350_000, "attempts": 8},
    )

    alerts = evaluate_security_rules(event)

    assert len(alerts) == 1
    assert alerts[0].severity == "HIGH"
    assert alerts[0].metadata["salary"] == "[REDACTED]"
    assert "compensation" not in alerts[0].metadata


def test_emergency_lock_revokes_sessions_and_object_grants(roles) -> None:
    owner = User.objects.create_user(email="owner@example.test", role=roles["owner"])
    member = User.objects.create_user(email="member@example.test", role=roles["member"])
    grant = create_user_session(user=member, fingerprint="browser")
    from apps.oauth.provider import create_personal_access_token

    oauth_grant = create_personal_access_token(user=member, scopes=["mcp:read"], name="Codex")
    object_grant = ProjectPermission.objects.create(
        user=member, project_id=uuid4(), permission=roles["permissions"]["project.view"]
    )

    events: list[AuditEventInput] = []
    lock = activate_emergency_lock(
        owner,
        reason="Подозрение на компрометацию",
        audit_sink=events.append,
    )

    grant.session.refresh_from_db()
    member.refresh_from_db()
    assert lock.is_active is True
    assert grant.session.revoked_at is not None
    assert member.access_revoked_at is not None
    assert ProjectPermission.objects.filter(pk=object_grant.pk).exists() is False
    from apps.oauth.provider import authenticate_access_token

    assert authenticate_access_token(oauth_grant.token) is None
    assert [event.action for event in events] == ["security.emergency_lock.activated"]
    assert events[0].metadata == {"affected_users": 1}


def test_non_owner_cannot_activate_emergency_lock(roles) -> None:
    member = User.objects.create_user(email="member@example.test", role=roles["member"])

    with pytest.raises(PermissionDenied):
        activate_emergency_lock(member, reason="Нет полномочий")


def test_security_center_is_read_only_for_owner_and_auditor_roles(
    authenticated_client, roles
) -> None:
    owner = User.objects.create_user(email="owner-center@example.test", role=roles["owner"])
    member = User.objects.create_user(email="member-center@example.test", role=roles["member"])

    client = authenticated_client(owner)
    response = client.get(reverse("security-center:index"))

    assert response.status_code == 200
    assert "Проверка цепочки аудита" in response.content.decode()
    assert "Недоступна в этом окружении" in response.content.decode()

    client = authenticated_client(member)
    assert client.get(reverse("security-center:index")).status_code == 403
