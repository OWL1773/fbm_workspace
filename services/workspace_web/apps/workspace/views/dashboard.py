from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from apps.workspace.models import Task
from apps.workspace.services.activities import activity_for
from apps.workspace.services.projects import projects_for

from .common import actor_from_request


def dashboard(request: HttpRequest) -> HttpResponse:
    actor = actor_from_request(request)
    projects = projects_for(actor)
    task_query = Task.objects.filter(project__in=projects).exclude(status=Task.Status.DONE)
    return render(
        request,
        "workspace/dashboard.html",
        {
            "projects": projects[:8],
            "open_task_count": task_query.count(),
            "assigned_tasks": task_query.filter(assignee=actor)[:8],
            "activity": Paginator(activity_for(actor), 20).get_page(request.GET.get("page", "1")),
        },
    )
