from __future__ import annotations

from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse, JsonResponse, StreamingHttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from pydantic import ValidationError

from apps.accounts.models import User
from apps.accounts.services import require_sensitive_session

from .services import ApprovalConstraints, approve_export, consume_download_grant
from .storage import DownloadStore, MinioDownloadStore


@never_cache
@require_POST
def download_export(
    request: HttpRequest, *, store: DownloadStore | None = None
) -> StreamingHttpResponse:
    if not isinstance(request.user, User) or not request.user.is_active:
        raise PermissionDenied("download unavailable")
    artifact = consume_download_grant(request.user, request.POST.get("token", ""))
    object_store = store or MinioDownloadStore()
    response = StreamingHttpResponse(
        object_store.chunks(artifact.object_key),
        content_type=artifact.content_type,
    )
    response["Content-Disposition"] = f'attachment; filename="{artifact.filename}"'
    response["Content-Length"] = str(artifact.size_bytes)
    response["Cache-Control"] = "no-store, max-age=0"
    response["Pragma"] = "no-cache"
    return response


@never_cache
@require_POST
def approve_export_view(request: HttpRequest, export_id: UUID) -> HttpResponse:
    actor = request.user
    if (
        not isinstance(actor, User)
        or actor.role.code != "OWNER"
        or request.headers.get("X-FBM-Finance-Origin") != "true"
    ):
        raise PermissionDenied("local owner access required")
    require_sensitive_session(request)
    try:
        constraints = ApprovalConstraints.model_validate(
            {
                "max_rows": request.POST.get("max_rows"),
                "max_bytes": request.POST.get("max_bytes"),
                "expires_at": request.POST.get("expires_at"),
            }
        )
        approval = approve_export(
            actor,
            export_id,
            int(request.POST.get("version", "0")),
            constraints,
        )
    except (ValidationError, ValueError, PermissionDenied):
        return JsonResponse({"error": "Согласование недоступно"}, status=403)
    return JsonResponse(
        {
            "approved": True,
            "export_id": str(approval.request_id),
        }
    )
