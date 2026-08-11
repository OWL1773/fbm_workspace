from __future__ import annotations

from uuid import UUID

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render

from apps.workspace.models import Specification
from apps.workspace.services.projects import projects_for

from .common import actor_from_request


def specification_detail(request: HttpRequest, specification_id: UUID) -> HttpResponse:
    actor = actor_from_request(request)
    try:
        specification = (
            Specification.objects.select_related("project")
            .prefetch_related("versions")
            .get(pk=specification_id, project__in=projects_for(actor))
        )
    except Specification.DoesNotExist as exc:
        raise Http404 from exc
    return render(
        request,
        "workspace/specification_detail.html",
        {"specification": specification},
    )
