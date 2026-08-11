from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from apps.security.health import collect_operational_health
from django.test import override_settings

pytestmark = pytest.mark.django_db


@override_settings(FBM_MIN_FREE_BYTES=1, BACKUP_STATUS_FILE="/definitely/missing/fbm.json")
def test_public_health_is_generic_and_never_exposes_component_details(client) -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response["Cache-Control"].startswith("no-store, max-age=0")
    assert b"database" not in response.content
    assert b"backup" not in response.content


def test_backup_health_detects_fresh_and_stale_status(tmp_path) -> None:
    now = datetime(2026, 8, 11, 12, 0, tzinfo=UTC)
    status_file = tmp_path / "last-success.json"
    status_file.write_text(
        json.dumps({"completed_at": (now - timedelta(hours=2)).isoformat()}),
        encoding="utf-8",
    )

    with override_settings(
        FBM_MIN_FREE_BYTES=1,
        FBM_MAX_BACKUP_AGE_SECONDS=3 * 60 * 60,
        BACKUP_STATUS_FILE=str(status_file),
    ):
        assert collect_operational_health(now=now).backup == "ok"

    with override_settings(
        FBM_MIN_FREE_BYTES=1,
        FBM_MAX_BACKUP_AGE_SECONDS=60 * 60,
        BACKUP_STATUS_FILE=str(status_file),
    ):
        assert collect_operational_health(now=now).backup == "stale"


@override_settings(DEBUG=False)
def test_production_404_is_generic(client) -> None:
    response = client.get("/path-that-does-not-exist")

    assert response.status_code == 404
    assert "Запрос не выполнен" in response.content.decode()
    assert "Resolver404" not in response.content.decode()
