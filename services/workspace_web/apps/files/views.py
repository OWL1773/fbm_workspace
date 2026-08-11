from __future__ import annotations

from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.models import User
from apps.workspace.services.projects import project_for_action

from .services import authorized_download, quarantine_upload
from .tasks import scan_attachment_task


def _actor(request: HttpRequest) -> User:
    if not isinstance(request.user, User):
        raise Http404
    return request.user


@require_POST
def upload_attachment(request: HttpRequest, project_id: UUID) -> HttpResponse:
    actor = _actor(request)
    upload = request.FILES.get("file")
    if upload is None:
        return JsonResponse({"error": "file is required"}, status=400)
    try:
        project = project_for_action(actor, project_id, "project.edit")
        attachment = quarantine_upload(actor, upload, project)
    except (PermissionDenied, ValidationError):
        return JsonResponse({"error": "upload rejected"}, status=400)
    transaction.on_commit(lambda: scan_attachment_task.delay(str(attachment.id)))
    return JsonResponse(
        {"id": str(attachment.id), "status": attachment.status},
        status=202,
    )


@require_GET
def download_attachment(request: HttpRequest, attachment_id: UUID) -> HttpResponse:
    actor = _actor(request)
    try:
        downloaded = authorized_download(actor, attachment_id)
    except PermissionDenied as exc:
        raise Http404 from exc
    response = HttpResponse(downloaded.content, content_type=downloaded.content_type)
    response["Content-Disposition"] = f'attachment; filename="{downloaded.filename}"'
    response["X-Content-SHA256"] = downloaded.sha256
    response["Cache-Control"] = "no-store, max-age=0"
    return response
