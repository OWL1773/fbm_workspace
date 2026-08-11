from __future__ import annotations

import pytest
from apps.catalog.query_schema import SemanticQuery
from apps.exports.policy import ExportCommand, ExportDecision, decide_export

pytestmark = pytest.mark.django_db


def _command(export_catalog, *, limit: int = 100, file_format: str = "CSV") -> ExportCommand:
    return ExportCommand.model_validate(
        {
            "dataset_id": export_catalog["dataset"].id,
            "query": SemanticQuery(
                dataset_id=export_catalog["dataset"].id,
                metrics=["row_count"],
                dimensions=["name"],
                limit=limit,
            ),
            "format": file_format,
            "reason": "Ежемесячная рабочая выгрузка",
        }
    )


def test_small_internal_export_is_allowed_without_approval(export_catalog) -> None:
    decision = decide_export(export_catalog["member"], _command(export_catalog, limit=100))

    assert decision == ExportDecision.ALLOW_SMALL_EXPORT


def test_confidential_or_large_export_requires_owner_approval(export_catalog) -> None:
    from apps.catalog.models import Dataset

    dataset = export_catalog["dataset"]
    dataset.classification = Dataset.Classification.CONFIDENTIAL
    dataset.save(update_fields=("classification",))
    assert decide_export(export_catalog["member"], _command(export_catalog, limit=100)) == (
        ExportDecision.REQUIRE_OWNER_APPROVAL
    )
    dataset.classification = Dataset.Classification.INTERNAL
    dataset.save(update_fields=("classification",))
    assert decide_export(export_catalog["member"], _command(export_catalog, limit=501)) == (
        ExportDecision.REQUIRE_OWNER_APPROVAL
    )


def test_foreign_or_unpermitted_export_is_denied(export_catalog, roles) -> None:
    from apps.accounts.models import User

    foreign = User.objects.create_user(
        email="foreign-export@example.test",
        password="long synthetic password",
        role=roles["member"],
    )

    assert decide_export(foreign, _command(export_catalog)) == ExportDecision.DENY


def test_hourly_and_concurrent_limits_fail_closed(export_catalog) -> None:
    from apps.exports.models import ExportRequest

    actor = export_catalog["member"]
    dataset = export_catalog["dataset"]
    for index in range(2):
        ExportRequest.objects.create(
            requested_by=actor,
            dataset=dataset,
            query_plan={},
            query_hash=str(index) * 64,
            format=ExportRequest.Format.CSV,
            reason="Concurrent synthetic export",
            status=ExportRequest.Status.APPROVED,
        )

    assert decide_export(actor, _command(export_catalog)) == ExportDecision.DENY
