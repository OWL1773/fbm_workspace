from __future__ import annotations

from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from apps.workspace.models import Task
from apps.workspace.services.projects import projects_for
from apps.workspace.services.tasks import CreateTaskCommand, create_task

from .common import actor_from_request


def task_detail(request: HttpRequest, task_id: UUID) -> HttpResponse:
    actor = actor_from_request(request)
    try:
        task = Task.objects.select_related("project", "assignee").get(
            pk=task_id, project__in=projects_for(actor)
        )
    except Task.DoesNotExist as exc:
        raise Http404 from exc
    return render(request, "workspace/task_detail.html", {"task": task})


@require_http_methods(["POST"])
def task_create(request: HttpRequest, project_id: UUID) -> HttpResponse:
    actor = actor_from_request(request)
    assignee_raw = request.POST.get("assignee_id", "")
    try:
        task = create_task(
            actor,
            CreateTaskCommand(
                project_id=project_id,
                title=request.POST.get("title", ""),
                description=request.POST.get("description", ""),
                assignee_id=UUID(assignee_raw) if assignee_raw else None,
                checklist=tuple(request.POST.getlist("checklist")),
            ),
        )
    except (PermissionDenied, ValidationError, ValueError) as exc:
        return HttpResponse(str(exc), status=400)
    return render(request, "workspace/partials/task_row.html", {"task": task}, status=201)
