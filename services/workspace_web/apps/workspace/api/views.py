from __future__ import annotations

from uuid import UUID

from django.core.paginator import Paginator
from django.http import Http404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.models import User
from apps.workspace.models import Project
from apps.workspace.services.projects import projects_for, search_projects

from .serializers import ProjectSerializer


def _actor(request: Request) -> User:
    if not isinstance(request.user, User) or not request.user.is_active:
        raise Http404
    return request.user


@api_view(["GET"])
def project_list(request: Request) -> Response:
    actor = _actor(request)
    query = request.query_params.get("q", "")
    projects = search_projects(actor, query)
    status = request.query_params.get("status", "")
    if status in Project.Status.values:
        projects = projects.filter(status=status)
    page = Paginator(projects, 50).get_page(
        request.query_params.get("page", "1")
    )
    items: list[Project] = list(page.object_list)
    serializer = ProjectSerializer(items, many=True)
    return Response(
        {
            "count": page.paginator.count,
            "next": page.next_page_number() if page.has_next() else None,
            "previous": page.previous_page_number() if page.has_previous() else None,
            "results": serializer.data,
        }
    )


@api_view(["GET"])
def project_detail(request: Request, project_id: UUID) -> Response:
    actor = _actor(request)
    try:
        project = projects_for(actor).get(pk=project_id)
    except Project.DoesNotExist as exc:
        raise Http404 from exc
    return Response(ProjectSerializer(project).data)
