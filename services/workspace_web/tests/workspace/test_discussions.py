from __future__ import annotations

import pytest
from apps.accounts.models import ProjectPermission, User
from apps.workspace.models import Client, Decision, Discussion, Project, ProjectMember, Task
from apps.workspace.services.comments import (
    add_discussion_message,
    convert_message_to_task,
    pin_decision,
)

pytestmark = pytest.mark.django_db


def test_discussion_message_mentions_and_converts_to_task(roles) -> None:
    owner = User.objects.create_user(email="owner@example.test", role=roles["owner"])
    editor = User.objects.create_user(email="editor@example.test", role=roles["admin"])
    mentioned = User.objects.create_user(email="analyst@example.test", role=roles["member"])
    project = Project.objects.create(
        client=Client.objects.create(name="Клиент", slug="client"),
        name="Проект",
        code="DISC",
        created_by=owner,
    )
    for user in (editor, mentioned):
        ProjectMember.objects.create(project=project, user=user)
    ProjectPermission.objects.create(
        user=editor, project_id=project.id, permission=roles["permissions"]["project.edit"]
    )
    discussion = Discussion.objects.create(project=project, title="Запуск", created_by=editor)

    message = add_discussion_message(
        editor,
        discussion_id=discussion.id,
        body="@analyst@example.test проверь метрики",
    )
    task = convert_message_to_task(editor, message_id=message.id, title="Проверить метрики")
    decision = pin_decision(
        editor,
        project_id=project.id,
        discussion_id=discussion.id,
        title="Запускаем",
        body="После проверки метрик",
    )

    assert list(message.mentions.values_list("id", flat=True)) == [mentioned.id]
    assert Task.objects.get(pk=task.pk).source_discussion_message_id == message.id
    assert Decision.objects.get(pk=decision.pk).pinned_at is not None
