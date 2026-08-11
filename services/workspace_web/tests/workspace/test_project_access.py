from __future__ import annotations

import pytest
from apps.accounts.models import ProjectPermission, User
from apps.workspace.models import Client, Project, ProjectMember
from apps.workspace.services.projects import projects_for

pytestmark = pytest.mark.django_db


def _project(*, owner: User, name: str, code: str) -> Project:
    client = Client.objects.create(name=f"Клиент {name}", slug=f"client-{code.lower()}")
    return Project.objects.create(
        client=client,
        name=name,
        code=code,
        description="Публичное описание",
        internal_notes="Скрытая заметка владельца",
        created_by=owner,
    )


def test_project_queryset_requires_membership_and_object_grant(roles) -> None:
    owner = User.objects.create_user(email="owner@example.test", role=roles["owner"])
    member = User.objects.create_user(email="member@example.test", role=roles["member"])
    allowed = _project(owner=owner, name="Доступный", code="ALLOW")
    denied = _project(owner=owner, name="Чужой", code="DENY")
    ProjectMember.objects.create(project=allowed, user=member)
    ProjectPermission.objects.create(
        user=member, project_id=allowed.id, permission=roles["permissions"]["project.view"]
    )

    assert list(projects_for(member)) == [allowed]
    assert set(projects_for(owner)) == {allowed, denied}


def test_api_omits_unauthorized_projects_and_internal_fields(roles, authenticated_client) -> None:
    owner = User.objects.create_user(email="owner@example.test", role=roles["owner"])
    member = User.objects.create_user(email="member@example.test", role=roles["member"])
    allowed = _project(owner=owner, name="Доступный", code="ALLOW")
    denied = _project(owner=owner, name="Чужой", code="DENY")
    ProjectMember.objects.create(project=allowed, user=member)
    ProjectPermission.objects.create(
        user=member, project_id=allowed.id, permission=roles["permissions"]["project.view"]
    )
    client = authenticated_client(member)

    response = client.get("/api/v1/projects/")

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["results"]] == [str(allowed.id)]
    assert "internal_notes" not in body["results"][0]
    assert "password" not in str(body).lower()
    assert client.get(f"/api/v1/projects/{denied.id}/").status_code == 404


def test_html_project_detail_is_idor_safe(roles, authenticated_client) -> None:
    owner = User.objects.create_user(email="owner@example.test", role=roles["owner"])
    member = User.objects.create_user(email="member@example.test", role=roles["member"])
    denied = _project(owner=owner, name="Чужой проект", code="PRIVATE")
    client = authenticated_client(member)

    response = client.get(f"/projects/{denied.id}/")

    assert response.status_code == 404
    assert "Чужой проект" not in response.content.decode()
