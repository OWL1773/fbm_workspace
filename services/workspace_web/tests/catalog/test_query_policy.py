from __future__ import annotations

import pytest
from apps.catalog.policy import QueryDenied, plan_query
from apps.catalog.query_schema import SemanticQuery
from django.core.exceptions import ValidationError as DjangoValidationError
from pydantic import ValidationError

pytestmark = pytest.mark.django_db


def test_schema_rejects_sql_shape_bad_operators_and_over_limit(channel_catalog) -> None:
    dataset_id = channel_catalog["dataset"].id

    with pytest.raises(ValidationError):
        SemanticQuery.model_validate(
            {"dataset_id": dataset_id, "metrics": ["channel_count"], "sql": "DROP TABLE x"}
        )
    with pytest.raises(ValidationError):
        SemanticQuery.model_validate(
            {
                "dataset_id": dataset_id,
                "metrics": ["channel_count"],
                "filters": [{"field": "status", "operator": "raw_sql", "value": "1=1"}],
            }
        )
    with pytest.raises(ValidationError):
        SemanticQuery(
            dataset_id=dataset_id,
            metrics=["channel_count"],
            limit=1001,
        )


def test_data_source_configuration_rejects_embedded_credentials(channel_catalog) -> None:
    from apps.catalog.models import DataSource

    source = DataSource(
        project=channel_catalog["project"],
        name="Unsafe",
        adapter_type=DataSource.AdapterType.HTTP_API,
        config={"base_url": "https://api.example.test", "token": "TOKEN-CANARY"},
    )

    with pytest.raises(DjangoValidationError, match="mounted file"):
        source.full_clean()


def test_policy_rejects_unknown_and_globally_hidden_fields(channel_catalog) -> None:
    actor = channel_catalog["member"]
    dataset_id = channel_catalog["dataset"].id

    for field in ("unknown", "salary"):
        query = SemanticQuery.model_validate(
            {
                "dataset_id": dataset_id,
                "metrics": ["channel_count"],
                "filters": [{"field": field, "operator": "eq", "value": "x"}],
            }
        )
        with pytest.raises(QueryDenied, match="field unavailable"):
            plan_query(actor, query)


def test_plan_contains_only_normalized_allowlisted_fields(channel_catalog) -> None:
    query = SemanticQuery.model_validate(
        {
            "dataset_id": channel_catalog["dataset"].id,
            "metrics": ["channel_count"],
            "dimensions": ["platform"],
            "filters": [
                {"field": "status", "operator": "eq", "value": "active"},
                {"field": "platform", "operator": "eq", "value": "youtube"},
            ],
            "order_by": [{"field": "platform", "direction": "asc"}],
            "limit": 100,
        }
    )

    plan = plan_query(channel_catalog["member"], query)

    assert [field.name for field in plan.projections] == ["channel_count", "platform"]
    assert [item.source_name for item in plan.filters] == ["status", "platform"]
    serialized = plan.model_dump_json()
    assert "salary" not in serialized.casefold()
    assert "sql" not in serialized.casefold()


def test_permission_revocation_applies_when_existing_plan_is_executed(channel_catalog) -> None:
    from apps.accounts.models import DatasetPermission
    from apps.catalog.services import execute_plan

    actor = channel_catalog["member"]
    query = SemanticQuery(
        dataset_id=channel_catalog["dataset"].id,
        metrics=["channel_count"],
    )
    plan = plan_query(actor, query)
    DatasetPermission.objects.filter(
        user=actor,
        dataset_id=query.dataset_id,
        permission__codename="dataset.query",
    ).delete()

    with pytest.raises(QueryDenied):
        execute_plan(actor, plan)


def test_large_plan_creates_auditable_query_job(channel_catalog, monkeypatch) -> None:
    from apps.catalog import tasks
    from apps.catalog.models import QueryJob
    from apps.catalog.services import execute_plan

    channel_catalog["dataset"].sync_row_limit = 1
    channel_catalog["dataset"].save(update_fields=("sync_row_limit",))
    plan = plan_query(
        channel_catalog["member"],
        SemanticQuery(
            dataset_id=channel_catalog["dataset"].id,
            metrics=["channel_count"],
            limit=2,
        ),
    )
    queued: list[str] = []
    monkeypatch.setattr(tasks.run_query_job, "delay", lambda job_id: queued.append(job_id))
    monkeypatch.setattr("apps.catalog.services.transaction.on_commit", lambda callback: callback())

    result = execute_plan(channel_catalog["member"], plan)

    job = QueryJob.objects.get()
    assert result.status == "QUEUED"
    assert result.job_id == job.id
    assert queued == [str(job.id)]
