from __future__ import annotations

from uuid import UUID

from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render

from apps.workspace.models import Project
from apps.workspace.services.projects import projects_for, search_projects

from .common import actor_from_request


def project_list(request: HttpRequest) -> HttpResponse:
    actor = actor_from_request(request)
    query = request.GET.get("q", "")
    projects = search_projects(actor, query)
    status = request.GET.get("status", "")
    if status in Project.Status.values:
        projects = projects.filter(status=status)
    page = Paginator(projects, 25).get_page(request.GET.get("page", "1"))
    return render(
        request,
        "workspace/project_list.html",
        {"page": page, "query": query, "status": status, "statuses": Project.Status.choices},
    )


def project_detail(request: HttpRequest, project_id: UUID) -> HttpResponse:
    actor = actor_from_request(request)
    try:
        project = projects_for(actor).get(pk=project_id)
    except Project.DoesNotExist as exc:
        raise Http404 from exc
    return render(
        request,
        "workspace/project_detail.html",
        {
            "project": project,
            "tasks": project.tasks.select_related("assignee")[:20],
            "specifications": project.specifications.all()[:10],
            "discussions": project.discussions.all()[:10],
            "decisions": project.decisions.filter(pinned_at__isnull=False)[:10],
        },
    )
