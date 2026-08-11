from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.django_db


def test_preview_api_filters_fields_adds_watermark_and_disables_cache(
    channel_catalog, authenticated_client, caplog
) -> None:
    member = channel_catalog["member"]
    response = authenticated_client(member).post(
        "/api/v1/catalog/query/",
        data=json.dumps(
            {
                "dataset_id": str(channel_catalog["dataset"].id),
                "metrics": ["channel_count"],
                "filters": [
                    {"field": "platform", "operator": "eq", "value": "youtube"},
                    {"field": "status", "operator": "eq", "value": "active"},
                ],
                "limit": 10,
            }
        ),
        content_type="application/json",
    )

    assert response.status_code == 200
    assert response["Cache-Control"].startswith("no-store")
    body = response.json()
    assert body["rows"] == [{"channel_count": 2}]
    assert member.email in body["watermark"]
    assert set(body) == {
        "status",
        "columns",
        "rows",
        "row_count",
        "byte_count",
        "truncated",
        "watermark",
        "job_id",
    }
    combined = response.content.decode() + caplog.text
    assert "SALARY-CANARY" not in combined
    assert "salary" not in combined.casefold()


def test_preview_rejects_unrelated_sql_key(channel_catalog, authenticated_client) -> None:
    response = authenticated_client(channel_catalog["member"]).post(
        "/api/v1/catalog/query/",
        data=json.dumps(
            {
                "dataset_id": str(channel_catalog["dataset"].id),
                "metrics": ["channel_count"],
                "sql": "select * from finance.sensitive_rate",
            }
        ),
        content_type="application/json",
    )

    assert response.status_code == 400
    assert "finance" not in response.content.decode().casefold()
