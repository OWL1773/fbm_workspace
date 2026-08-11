from __future__ import annotations

from datetime import timedelta

import pytest
from apps.catalog.query_schema import SemanticQuery
from apps.exports.models import ExportApproval, ExportRequest
from apps.exports.policy import ExportCommand
from apps.exports.services import ApprovalConstraints, approve_export, create_export_request
from django.core.exceptions import PermissionDenied
from django.utils import timezone

pytestmark = pytest.mark.django_db


def test_owner_approval_is_versioned_and_cannot_be_replayed(export_catalog, monkeypatch) -> None:
    dataset = export_catalog["dataset"]
    command = ExportCommand(
        dataset_id=dataset.id,
        query=SemanticQuery(
            dataset_id=dataset.id,
            metrics=["row_count"],
            dimensions=["name"],
            limit=600,
        ),
        format="CSV",
        reason="Large synthetic export",
    )
    monkeypatch.setattr("apps.exports.services.transaction.on_commit", lambda callback: None)
    request = create_export_request(export_catalog["member"], command)
    assert request.status == ExportRequest.Status.PENDING_APPROVAL
    initial_version = request.version
    constraints = ApprovalConstraints(
        max_rows=600,
        max_bytes=500_000,
        expires_at=timezone.now() + timedelta(hours=1),
    )

    approval = approve_export(
        export_catalog["owner"],
        request.id,
        initial_version,
        constraints,
    )

    assert approval.request_id == request.id
    assert ExportApproval.objects.count() == 1
    with pytest.raises(PermissionDenied, match="stale"):
        approve_export(
            export_catalog["owner"],
            request.id,
            initial_version,
            constraints,
        )
