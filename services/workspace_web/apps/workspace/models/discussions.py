from __future__ import annotations

from django.conf import settings
from django.db import models

from .base import UuidTimestampModel
from .projects import Project
from .tasks import Task


class Discussion(UuidTimestampModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="discussions")
    title = models.CharField(max_length=240)
    is_closed = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_discussions"
    )


class DiscussionMessage(UuidTimestampModel):
    discussion = models.ForeignKey(Discussion, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="discussion_messages"
    )
    body = models.TextField()
    edited_at = models.DateTimeField(null=True, blank=True)
    mentions = models.ManyToManyField(
        settings.AUTH_USER_MODEL, related_name="mentioned_in_discussion_messages", blank=True
    )

    class Meta:
        ordering = ("created_at", "id")


class Comment(UuidTimestampModel):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="task_comments"
    )
    body = models.TextField()
    edited_at = models.DateTimeField(null=True, blank=True)
    mentions = models.ManyToManyField(
        settings.AUTH_USER_MODEL, related_name="mentioned_in_comments", blank=True
    )

    class Meta:
        ordering = ("created_at", "id")


class CommentRevision(UuidTimestampModel):
    comment = models.ForeignKey(Comment, on_delete=models.CASCADE, related_name="revisions")
    body = models.TextField()
    edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="comment_revisions"
    )


class Decision(UuidTimestampModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="decisions")
    discussion = models.ForeignKey(
        Discussion, on_delete=models.SET_NULL, null=True, blank=True, related_name="decisions"
    )
    title = models.CharField(max_length=240)
    body = models.TextField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_decisions"
    )
    pinned_at = models.DateTimeField(null=True, blank=True)
    pinned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="pinned_decisions",
    )

    class Meta:
        ordering = ("-pinned_at", "-created_at")
