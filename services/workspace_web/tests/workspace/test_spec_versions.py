from __future__ import annotations

import pytest
from apps.accounts.models import ProjectPermission, User
from apps.workspace.models import Client, Project, ProjectMember, SpecificationVersion
from apps.workspace.services.specifications import (
    create_specification,
    create_specification_version,
)
from django.core.exceptions import ValidationError

pytestmark = pytest.mark.django_db


def test_specification_versions_are_monotonic_and_immutable(roles) -> None:
    owner = User.objects.create_user(email="owner@example.test", role=roles["owner"])
    editor = User.objects.create_user(email="editor@example.test", role=roles["admin"])
    project = Project.objects.create(
        client=Client.objects.create(name="Клиент", slug="client"),
        name="Проект",
        code="SPEC",
        created_by=owner,
    )
    ProjectMember.objects.create(project=project, user=editor)
    ProjectPermission.objects.create(
        user=editor, project_id=project.id, permission=roles["permissions"]["project.edit"]
    )
    specification = create_specification(
        editor, project_id=project.id, title="Техническое задание", body="Версия один"
    )

    second = create_specification_version(editor, specification.id, body="Версия два")

    assert second.version_number == 2
    assert specification.versions.count() == 2
    second.body = "Подмена"
    with pytest.raises(ValidationError):
        second.save()
    assert SpecificationVersion.objects.get(pk=second.pk).body == "Версия два"
