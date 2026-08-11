from __future__ import annotations

from celery import shared_task
from django.utils import timezone

from .models import QueryJob
from .query_schema import QueryPlan
from .services import execute_plan


@shared_task(name="apps.catalog.tasks.run_query_job")  # type: ignore[untyped-decorator]
def run_query_job(job_id: str) -> None:
    try:
        job = QueryJob.objects.select_related("actor", "actor__role", "dataset").get(pk=job_id)
    except (QueryJob.DoesNotExist, ValueError):
        return
    if job.status != QueryJob.Status.PENDING:
        return
    job.status = QueryJob.Status.RUNNING
    job.started_at = timezone.now()
    job.save(update_fields=("status", "started_at"))
    try:
        result = execute_plan(job.actor, QueryPlan.model_validate(job.plan), force_sync=True)
    except Exception:
        job.status = QueryJob.Status.FAILED
        job.error_code = "QUERY_UNAVAILABLE"
    else:
        job.status = QueryJob.Status.COMPLETE
        job.row_count = result.row_count
        job.byte_count = result.byte_count
        job.result = result.model_dump(mode="json")
    job.completed_at = timezone.now()
    job.save(
        update_fields=(
            "status",
            "row_count",
            "byte_count",
            "result",
            "error_code",
            "completed_at",
        )
    )
