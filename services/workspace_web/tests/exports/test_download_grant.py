from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest
from apps.exports.models import DownloadGrant, ExportArtifact, ExportRequest
from apps.exports.services import consume_download_grant, create_download_grant
from django.core.exceptions import PermissionDenied
from django.utils import timezone

pytestmark = pytest.mark.django_db


def _ready_export(export_catalog) -> ExportRequest:
    request = ExportRequest.objects.create(
        requested_by=export_catalog["member"],
        dataset=export_catalog["dataset"],
        query_plan={"query_hash": "0" * 64},
        query_hash="0" * 64,
        format=ExportRequest.Format.CSV,
        reason="Synthetic ready export",
        status=ExportRequest.Status.READY,
        approved_max_rows=100,
        approved_max_bytes=100_000,
    )
    ExportArtifact.objects.create(
        request=request,
        object_key=f"exports/{request.id}/{uuid4()}.csv",
        manifest_object_key=f"exports/{request.id}/{uuid4()}.manifest.json",
        filename="export.csv",
        content_type="text/csv",
        size_bytes=100,
        sha256="0" * 64,
        manifest={"row_count": 2},
        expires_at=timezone.now() + timedelta(hours=1),
    )
    return request


def test_download_grant_is_random_hashed_and_single_use(export_catalog) -> None:
    request = _ready_export(export_catalog)
    grant, raw_token = create_download_grant(export_catalog["member"], request.id)

    assert raw_token not in grant.token_hash
    artifact = consume_download_grant(export_catalog["member"], raw_token)
    assert artifact.request_id == request.id
    with pytest.raises(PermissionDenied):
        consume_download_grant(export_catalog["member"], raw_token)


def test_foreign_expired_and_blocked_grants_are_denied(export_catalog, roles) -> None:
    from apps.accounts.models import User

    request = _ready_export(export_catalog)
    _, raw_token = create_download_grant(export_catalog["member"], request.id)
    foreign = User.objects.create_user(
        email="foreign-download@example.test",
        password="long synthetic password",
        role=roles["member"],
    )
    with pytest.raises(PermissionDenied):
        consume_download_grant(foreign, raw_token)

    DownloadGrant.objects.filter().update(expires_at=timezone.now() - timedelta(seconds=1))
    with pytest.raises(PermissionDenied):
        consume_download_grant(export_catalog["member"], raw_token)

    _, blocked_token = create_download_grant(export_catalog["member"], request.id)
    export_catalog["member"].access_revoked_at = timezone.now()
    export_catalog["member"].save(update_fields=("access_revoked_at",))
    with pytest.raises(PermissionDenied):
        consume_download_grant(export_catalog["member"], blocked_token)


def test_download_view_proxies_bytes_without_a_storage_url(export_catalog) -> None:
    from apps.exports.views import download_export
    from django.test import RequestFactory

    request_model = _ready_export(export_catalog)
    _, raw_token = create_download_grant(export_catalog["member"], request_model.id)

    class Store:
        def chunks(self, key: str):
            assert key == request_model.artifact.object_key
            yield b"safe-export-content"

    request = RequestFactory().post("/exports/download/", {"token": raw_token})
    request.user = export_catalog["member"]
    response = download_export(request, store=Store())

    assert response.status_code == 200
    assert response["Cache-Control"].startswith("no-store")
    assert "http" not in response["Content-Disposition"]
    assert b"".join(response.streaming_content) == b"safe-export-content"


def test_emergency_lock_cancels_pending_exports_and_revokes_grants(export_catalog) -> None:
    from apps.security_center.rules import activate_emergency_lock

    ready = _ready_export(export_catalog)
    grant, _ = create_download_grant(export_catalog["member"], ready.id)
    pending = ExportRequest.objects.create(
        requested_by=export_catalog["member"],
        dataset=export_catalog["dataset"],
        query_plan={},
        query_hash="1" * 64,
        format=ExportRequest.Format.CSV,
        reason="Synthetic pending export",
        status=ExportRequest.Status.APPROVED,
    )

    activate_emergency_lock(
        export_catalog["owner"], reason="Synthetic incident", audit_sink=lambda event: None
    )

    pending.refresh_from_db()
    grant.refresh_from_db()
    assert pending.status == ExportRequest.Status.CANCELLED
    assert grant.revoked_at is not None
