from __future__ import annotations

from uuid import UUID

from django.contrib.postgres.search import SearchQuery, SearchVector
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.models import Q, QuerySet

from apps.accounts.models import ProjectPermission, User
from apps.security.permissions import authorize
from apps.workspace.models import Project


def projects_for(user: User) -> QuerySet[Project]:
    base = Project.objects.select_related("client", "created_by").all()
    if not user.is_active or user.access_revoked_at is not None:
        return base.none()
    if user.role.code == "OWNER":
        return base
    if not user.role.permissions.filter(codename="project.view").exists():
        return base.none()
    allowed_ids = ProjectPermission.objects.filter(
        user=user, permission__codename="project.view"
    ).values("project_id")
    return base.filter(memberships__user=user, id__in=allowed_ids).distinct()


def project_for_action(user: User, project_id: UUID, action: str) -> Project:
    try:
        project = Project.objects.select_related("client", "created_by").get(pk=project_id)
    except Project.DoesNotExist as exc:
        raise PermissionDenied("project unavailable") from exc
    if user.role.code != "OWNER" and not project.memberships.filter(user=user).exists():
        raise PermissionDenied("project unavailable")
    if not authorize(user, action, project).allowed:
        raise PermissionDenied("project unavailable")
    return project


def search_projects(user: User, query: str) -> QuerySet[Project]:
    projects = projects_for(user)
    normalized = query.strip()
    if not normalized:
        return projects
    if connection.vendor == "postgresql":
        vector = (
            SearchVector("name", weight="A")
            + SearchVector("code", weight="A")
            + SearchVector("description", weight="B")
        )
        return projects.annotate(search_document=vector).filter(
            search_document=SearchQuery(normalized, search_type="websearch", config="russian")
        )
    return projects.filter(
        Q(name__icontains=normalized)
        | Q(code__icontains=normalized)
        | Q(description__icontains=normalized)
    )
