from __future__ import annotations

from django.db.models import QuerySet

from apps.accounts.models import User
from apps.workspace.models import ActivityEvent

from .projects import projects_for


def activity_for(user: User) -> QuerySet[ActivityEvent]:
    return ActivityEvent.objects.filter(project__in=projects_for(user)).select_related(
        "project", "actor"
    )
