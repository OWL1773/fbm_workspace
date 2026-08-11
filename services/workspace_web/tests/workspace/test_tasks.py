from __future__ import annotations

import pytest
from apps.accounts.models import ProjectPermission, User
from apps.workspace.models import Client, Project, ProjectMember, Task, TaskChecklistItem
from apps.workspace.services.comments import AddCommentCommand, add_comment, edit_comment
from apps.workspace.services.tasks import CreateTaskCommand, create_task
from django.core.exceptions import PermissionDenied, ValidationError

pytestmark = pytest.mark.django_db


def _setup_project(roles):
    owner = User.objects.create_user(email="owner@example.test", role=roles["owner"])
    member = User.objects.create_user(email="member@example.test", role=roles["admin"])
    outsider = User.objects.create_user(email="outsider@example.test", role=roles["admin"])
    project = Project.objects.create(
        client=Client.objects.create(name="Клиент", slug="client"),
        name="Проект",
        code="PRJ",
        created_by=owner,
    )
    ProjectMember.objects.create(project=project, user=member)
    ProjectPermission.objects.create(
        user=member, project_id=project.id, permission=roles["permissions"]["project.edit"]
    )
    return owner, member, outsider, project


def test_create_task_checks_project_scope_and_assignee_membership(roles) -> None:
    _, member, outsider, project = _setup_project(roles)

    task = create_task(
        member,
        CreateTaskCommand(
            project_id=project.id,
            title="Подготовить отчёт",
            description="Сверить метрики",
            assignee_id=member.id,
            checklist=("Получить данные", "Проверить итог"),
        ),
    )

    assert Task.objects.get(pk=task.pk).created_by == member
    assert list(TaskChecklistItem.objects.filter(task=task).values_list("text", flat=True)) == [
        "Получить данные",
        "Проверить итог",
    ]
    with pytest.raises(ValidationError):
        create_task(
            member,
            CreateTaskCommand(project_id=project.id, title="IDOR", assignee_id=outsider.id),
        )


def test_create_task_denies_actor_without_object_grant(roles) -> None:
    _, _, outsider, project = _setup_project(roles)

    with pytest.raises(PermissionDenied):
        create_task(outsider, CreateTaskCommand(project_id=project.id, title="Чужая задача"))


def test_comment_mentions_project_member_and_preserves_edit_history(roles) -> None:
    owner, member, _, project = _setup_project(roles)
    task = create_task(owner, CreateTaskCommand(project_id=project.id, title="Обсудить данные"))

    comment = add_comment(
        owner,
        AddCommentCommand(
            task_id=task.id,
            body="@member@example.test посмотри, пожалуйста",
        ),
    )
    mentioned_ids = list(comment.mentions.values_list("id", flat=True))
    updated = edit_comment(owner, comment.id, body="Исправленный комментарий")

    assert mentioned_ids == [member.id]
    assert updated.revisions.get().body == "@member@example.test посмотри, пожалуйста"
