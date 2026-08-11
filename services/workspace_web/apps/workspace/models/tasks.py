from __future__ import annotations

from typing import ClassVar

from django.conf import settings
from django.db import models

from .base import UuidTimestampModel
from .projects import Project


class Task(UuidTimestampModel):
    class Status(models.TextChoices):
        OPEN = "OPEN", "Открыта"
        IN_PROGRESS = "IN_PROGRESS", "В работе"
        BLOCKED = "BLOCKED", "Заблокирована"
        DONE = "DONE", "Готово"

    class Priority(models.TextChoices):
        LOW = "LOW", "Низкий"
        NORMAL = "NORMAL", "Обычный"
        HIGH = "HIGH", "Высокий"
        URGENT = "URGENT", "Срочный"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="tasks")
    title = models.CharField(max_length=240)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    priority = models.CharField(max_length=16, choices=Priority.choices, default=Priority.NORMAL)
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_tasks",
    )
    due_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_tasks"
    )
    source_discussion_message_id = models.UUIDField(null=True, blank=True, unique=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=("project", "status"), name="workspace_task_project_status")
        ]

class TaskChecklistItem(UuidTimestampModel):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="checklist_items")
    text = models.CharField(max_length=300)
    position = models.PositiveIntegerField()
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="completed_checklist_items",
    )

    class Meta:
        ordering = ("position", "id")
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=("task", "position"), name="unique_task_item_position")
        ]
