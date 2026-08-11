from __future__ import annotations

from uuid import UUID

from django.core.exceptions import PermissionDenied
from pydantic import ValidationError
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.models import User
from apps.catalog.permissions import can_use_dataset

from .models import ExportRequest
from .policy import ExportCommand
from .services import create_download_grant, create_export_request


def _no_store(response: Response) -> Response:
    response["Cache-Control"] = "no-store, max-age=0"
    response["Pragma"] = "no-cache"
    return response


def _summary(export: ExportRequest) -> dict[str, object]:
    return {
        "id": str(export.id),
        "dataset_id": str(export.dataset_id),
        "format": export.format,
        "status": export.status,
        "version": export.version,
        "created_at": export.created_at.isoformat(),
        "ready": export.status == ExportRequest.Status.READY,
    }


@api_view(["POST"])
def create_export(request: Request) -> Response:
    if not isinstance(request.user, User) or not request.user.is_active:
        return _no_store(Response({"error": "Не найдено"}, status=404))
    try:
        command = ExportCommand.model_validate(request.data)
        export = create_export_request(request.user, command)
    except ValidationError:
        return _no_store(Response({"error": "Некорректный запрос"}, status=400))
    except PermissionDenied:
        return _no_store(Response({"error": "Выгрузка недоступна"}, status=403))
    return _no_store(Response(_summary(export), status=201))


@api_view(["GET"])
def export_status(request: Request, export_id: UUID) -> Response:
    if not isinstance(request.user, User) or not request.user.is_active:
        return _no_store(Response({"error": "Не найдено"}, status=404))
    try:
        export = ExportRequest.objects.select_related("dataset", "dataset__source").get(
            pk=export_id,
            requested_by=request.user,
        )
    except ExportRequest.DoesNotExist:
        return _no_store(Response({"error": "Не найдено"}, status=404))
    if not can_use_dataset(request.user, export.dataset, "dataset.export"):
        return _no_store(Response({"error": "Не найдено"}, status=404))
    return _no_store(Response(_summary(export)))


@api_view(["POST"])
def issue_download_grant(request: Request, export_id: UUID) -> Response:
    if not isinstance(request.user, User) or not request.user.is_active:
        return _no_store(Response({"error": "Не найдено"}, status=404))
    try:
        grant, raw_token = create_download_grant(request.user, export_id)
    except PermissionDenied:
        return _no_store(Response({"error": "Выгрузка недоступна"}, status=403))
    return _no_store(
        Response(
            {
                "download_token": raw_token,
                "expires_at": grant.expires_at.isoformat(),
                "single_use": True,
            },
            status=201,
        )
    )
