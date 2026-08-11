from __future__ import annotations

from pydantic import ValidationError
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.models import User

from .adapters.base import AdapterResultInvalid, AdapterUnavailable
from .models import Dataset
from .permissions import can_use_dataset
from .policy import QueryDenied, plan_query
from .query_schema import SemanticQuery
from .services import execute_plan


def _no_store(response: Response) -> Response:
    response["Cache-Control"] = "no-store, max-age=0"
    response["Pragma"] = "no-cache"
    return response


@api_view(["GET"])
def dataset_list(request: Request) -> Response:
    if not isinstance(request.user, User) or not request.user.is_active:
        return _no_store(Response({"error": "Не найдено"}, status=404))
    datasets = Dataset.objects.select_related("source").filter(
        is_enabled=True, source__is_enabled=True
    )
    results = []
    for dataset in datasets:
        if not can_use_dataset(request.user, dataset, "dataset.metadata"):
            continue
        fields = dataset.fields.filter(is_exposed=True, allowed_by_default=True)
        results.append(
            {
                "id": str(dataset.id),
                "name": dataset.name,
                "description": dataset.description,
                "classification": dataset.classification,
                "metrics": [field.name for field in fields if field.kind == "METRIC"],
                "dimensions": [field.name for field in fields if field.kind == "DIMENSION"],
            }
        )
    return _no_store(Response({"results": results}))


@api_view(["POST"])
def query_dataset(request: Request) -> Response:
    if not isinstance(request.user, User) or not request.user.is_active:
        return _no_store(Response({"error": "Не найдено"}, status=404))
    try:
        query = SemanticQuery.model_validate(request.data)
        plan = plan_query(request.user, query)
        dataset = Dataset.objects.select_related("source").get(pk=plan.dataset_id)
        if not can_use_dataset(request.user, dataset, "dataset.preview"):
            raise QueryDenied("dataset unavailable")
        base_session = getattr(request._request, "fbm_session", None)
        result = execute_plan(
            request.user,
            plan,
            session_id=str(getattr(base_session, "id", "")),
        )
    except ValidationError:
        return _no_store(Response({"error": "Некорректный запрос"}, status=400))
    except QueryDenied:
        return _no_store(Response({"error": "Набор данных недоступен"}, status=404))
    except (AdapterUnavailable, AdapterResultInvalid):
        return _no_store(
            Response({"error": "Источник временно недоступен"}, status=503)
        )
    response_status = status.HTTP_202_ACCEPTED if result.status == "QUEUED" else status.HTTP_200_OK
    return _no_store(Response(result.model_dump(mode="json"), status=response_status))


@api_view(["GET"])
def query_job_detail(request: Request, job_id: str) -> Response:
    if not isinstance(request.user, User) or not request.user.is_active:
        return _no_store(Response({"error": "Не найдено"}, status=404))
    from .models import QueryJob

    try:
        job = QueryJob.objects.select_related("dataset", "dataset__source").get(
            pk=job_id,
            actor=request.user,
        )
    except (QueryJob.DoesNotExist, ValueError):
        return _no_store(Response({"error": "Не найдено"}, status=404))
    if not can_use_dataset(request.user, job.dataset, "dataset.preview"):
        return _no_store(Response({"error": "Не найдено"}, status=404))
    payload = job.result or {
        "status": job.status,
        "columns": [],
        "rows": [],
        "row_count": job.row_count or 0,
        "byte_count": job.byte_count or 0,
        "truncated": False,
        "watermark": "",
        "job_id": str(job.id),
    }
    return _no_store(Response(payload))
