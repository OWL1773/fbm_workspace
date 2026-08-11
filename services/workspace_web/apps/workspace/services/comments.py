from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.workspace.models import (
    ActivityEvent,
    Comment,
    CommentRevision,
    Decision,
    Discussion,
    DiscussionMessage,
    Task,
)

from .projects import project_for_action
from .tasks import CreateTaskCommand, create_task

MENTION_PATTERN = re.compile(r"@([A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")


@dataclass(frozen=True, slots=True)
class AddCommentCommand:
    task_id: UUID
    body: str


def _mentioned_project_users(project_id: UUID, body: str) -> list[User]:
    emails = {match.lower() for match in MENTION_PATTERN.findall(body)}
    if not emails:
        return []
    return list(
        User.objects.filter(
            email__in=emails,
            is_active=True,
            project_memberships__project_id=project_id,
        ).distinct()
    )


@transaction.atomic
def add_comment(actor: User, command: AddCommentCommand) -> Comment:
    try:
        task = Task.objects.select_related("project").get(pk=command.task_id)
    except Task.DoesNotExist as exc:
        raise PermissionDenied("task unavailable") from exc
    project_for_action(actor, task.project_id, "project.edit")
    if not command.body.strip():
        raise ValidationError("comment body is required")
    comment = Comment.objects.create(task=task, author=actor, body=command.body.strip())
    comment.mentions.set(_mentioned_project_users(task.project_id, comment.body))
    ActivityEvent.objects.create(
        project=task.project,
        actor=actor,
        action="comment.created",
        resource_type="comment",
        resource_id=comment.id,
    )
    return comment


@transaction.atomic
def edit_comment(actor: User, comment_id: UUID, *, body: str) -> Comment:
    try:
        comment = (
            Comment.objects.select_for_update().select_related("task__project").get(pk=comment_id)
        )
    except Comment.DoesNotExist as exc:
        raise PermissionDenied("comment unavailable") from exc
    project_for_action(actor, comment.task.project_id, "project.edit")
    if comment.author_id != actor.id and actor.role.code not in {"OWNER", "ADMIN"}:
        raise PermissionDenied("comment unavailable")
    if not body.strip():
        raise ValidationError("comment body is required")
    CommentRevision.objects.create(comment=comment, body=comment.body, edited_by=actor)
    comment.body = body.strip()
    comment.edited_at = timezone.now()
    comment.save(update_fields=("body", "edited_at", "updated_at"))
    comment.mentions.set(_mentioned_project_users(comment.task.project_id, comment.body))
    return comment


@transaction.atomic
def add_discussion_message(actor: User, *, discussion_id: UUID, body: str) -> DiscussionMessage:
    try:
        discussion = Discussion.objects.select_related("project").get(pk=discussion_id)
    except Discussion.DoesNotExist as exc:
        raise PermissionDenied("discussion unavailable") from exc
    project_for_action(actor, discussion.project_id, "project.edit")
    if discussion.is_closed or not body.strip():
        raise ValidationError("discussion is closed or message is empty")
    message = DiscussionMessage.objects.create(
        discussion=discussion, author=actor, body=body.strip()
    )
    message.mentions.set(_mentioned_project_users(discussion.project_id, message.body))
    ActivityEvent.objects.create(
        project=discussion.project,
        actor=actor,
        action="discussion.message_created",
        resource_type="discussion_message",
        resource_id=message.id,
    )
    return message


@transaction.atomic
def convert_message_to_task(actor: User, *, message_id: UUID, title: str) -> Task:
    try:
        message = (
            DiscussionMessage.objects.select_for_update()
            .select_related("discussion__project")
            .get(pk=message_id)
        )
    except DiscussionMessage.DoesNotExist as exc:
        raise PermissionDenied("message unavailable") from exc
    if Task.objects.filter(source_discussion_message_id=message.id).exists():
        raise ValidationError("message has already been converted")
    return create_task(
        actor,
        CreateTaskCommand(
            project_id=message.discussion.project_id,
            title=title,
            description=message.body,
            source_discussion_message_id=message.id,
        ),
    )


@transaction.atomic
def pin_decision(
    actor: User,
    *,
    project_id: UUID,
    discussion_id: UUID | None,
    title: str,
    body: str,
) -> Decision:
    project = project_for_action(actor, project_id, "project.edit")
    discussion = None
    if discussion_id is not None:
        try:
            discussion = Discussion.objects.get(pk=discussion_id, project=project)
        except Discussion.DoesNotExist as exc:
            raise ValidationError("discussion is outside the project") from exc
    if not title.strip() or not body.strip():
        raise ValidationError("decision title and body are required")
    decision = Decision.objects.create(
        project=project,
        discussion=discussion,
        title=title.strip(),
        body=body.strip(),
        created_by=actor,
        pinned_at=timezone.now(),
        pinned_by=actor,
    )
    ActivityEvent.objects.create(
        project=project,
        actor=actor,
        action="decision.pinned",
        resource_type="decision",
        resource_id=decision.id,
    )
    return decision
