from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.accounts.models import User
from apps.workspace.models import ActivityEvent, ProjectMember, Task, TaskChecklistItem

from .projects import project_for_action


@dataclass(frozen=True, slots=True)
class CreateTaskCommand:
    project_id: UUID
    title: str
    description: str = ""
    assignee_id: UUID | None = None
    priority: str = Task.Priority.NORMAL
    due_at: datetime | None = None
    checklist: tuple[str, ...] = ()
    source_discussion_message_id: UUID | None = None


@transaction.atomic
def create_task(actor: User, command: CreateTaskCommand) -> Task:
    project = project_for_action(actor, command.project_id, "project.edit")
    title = command.title.strip()
    if not title:
        raise ValidationError("task title is required")
    assignee = None
    if command.assignee_id is not None:
        try:
            assignee = User.objects.get(pk=command.assignee_id, is_active=True)
        except User.DoesNotExist as exc:
            raise ValidationError("assignee is unavailable") from exc
        if not ProjectMember.objects.filter(project=project, user=assignee).exists():
            raise ValidationError("assignee must be a project member")
    task = Task.objects.create(
        project=project,
        title=title,
        description=command.description.strip(),
        assignee=assignee,
        priority=command.priority,
        due_at=command.due_at,
        created_by=actor,
        source_discussion_message_id=command.source_discussion_message_id,
    )
    TaskChecklistItem.objects.bulk_create(
        [
            TaskChecklistItem(task=task, text=text.strip(), position=position)
            for position, text in enumerate(command.checklist, start=1)
            if text.strip()
        ]
    )
    ActivityEvent.objects.create(
        project=project,
        actor=actor,
        action="task.created",
        resource_type="task",
        resource_id=task.id,
        metadata={"title": task.title},
    )
    return task
