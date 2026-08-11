from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from apps.accounts.models import ProjectPermission, User
from apps.security.permissions import authorize

pytestmark = pytest.mark.django_db


@dataclass(frozen=True)
class ProjectObject:
    project_id: UUID


def test_object_grant_cannot_exceed_role_ceiling(roles) -> None:
    member = User.objects.create_user(
        email="member@example.test", password="correct horse battery staple", role=roles["member"]
    )
    target = ProjectObject(project_id=uuid4())
    ProjectPermission.objects.create(
        user=member, project_id=target.project_id, permission=roles["permissions"]["project.edit"]
    )

    decision = authorize(member, "project.edit", target)

    assert decision.allowed is False
    assert decision.reason_code == "ROLE_CEILING"


def test_object_permission_is_checked_on_every_request(roles) -> None:
    member = User.objects.create_user(
        email="member2@example.test", password="correct horse battery staple", role=roles["member"]
    )
    target = ProjectObject(project_id=uuid4())
    grant = ProjectPermission.objects.create(
        user=member, project_id=target.project_id, permission=roles["permissions"]["project.view"]
    )

    assert authorize(member, "project.view", target).allowed is True
    grant.delete()
    assert authorize(member, "project.view", target).allowed is False


def test_owner_finance_permission_still_requires_local_step_up_at_view_boundary(roles) -> None:
    owner = User.objects.create_user(
        email="owner@example.test", password="correct horse battery staple", role=roles["owner"]
    )

    decision = authorize(owner, "finance.detail", None)

    assert decision.allowed is True
