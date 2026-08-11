from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from apps.catalog.adapters.base import (
    AdapterResultInvalid,
    AdapterUnavailable,
    build_result,
    validated_credential_path,
)
from apps.catalog.adapters.clickhouse import ClickHouseAdapter
from apps.catalog.adapters.file import FileAdapter
from apps.catalog.adapters.http_api import HttpApiAdapter
from apps.catalog.adapters.mock import MockAdapter
from apps.catalog.adapters.postgres import compile_select
from apps.catalog.adapters.superset import SupersetAdapter
from apps.catalog.policy import plan_query
from apps.catalog.query_schema import SemanticQuery

pytestmark = pytest.mark.django_db


def test_mock_adapter_answers_active_youtube_channel_count(channel_catalog) -> None:
    plan = plan_query(
        channel_catalog["member"],
        SemanticQuery.model_validate(
            {
                "dataset_id": channel_catalog["dataset"].id,
                "metrics": ["channel_count"],
                "filters": [
                    {"field": "platform", "operator": "eq", "value": "youtube"},
                    {"field": "status", "operator": "eq", "value": "active"},
                ],
                "limit": 10,
            }
        ),
    )

    result = MockAdapter(channel_catalog["source"].config).execute(plan)

    assert result.rows == [{"channel_count": 2}]
    assert "SALARY-CANARY" not in result.model_dump_json()


def test_postgres_compiler_keeps_injection_value_out_of_statement(channel_catalog) -> None:
    injection = "active'; DROP TABLE channels; --"
    plan = plan_query(
        channel_catalog["member"],
        SemanticQuery.model_validate(
            {
                "dataset_id": channel_catalog["dataset"].id,
                "metrics": ["channel_count"],
                "filters": [{"field": "status", "operator": "eq", "value": injection}],
            }
        ),
    )

    statement, parameters = compile_select(plan)
    rendered = statement.as_string()

    assert injection not in rendered
    assert parameters == [injection, plan.limit + 1]
    assert "DROP TABLE" not in rendered
    assert '"channels"' in rendered


def test_masking_is_applied_before_result_serialization(channel_catalog) -> None:
    plan = plan_query(
        channel_catalog["member"],
        SemanticQuery(
            dataset_id=channel_catalog["dataset"].id,
            metrics=["channel_count"],
            dimensions=["channel_name"],
            limit=10,
        ),
    )

    result = MockAdapter(channel_catalog["source"].config).execute(plan)

    assert {row["channel_name"] for row in result.rows} == {"O•e", "T•o", "T•••e", "F••r"}
    assert "One" not in result.model_dump_json()


def test_http_adapter_uses_allowlisted_destination_without_redirects(
    channel_catalog, monkeypatch
) -> None:
    import apps.catalog.adapters.http_api as http_module

    plan = plan_query(
        channel_catalog["member"],
        SemanticQuery(dataset_id=channel_catalog["dataset"].id, metrics=["channel_count"]),
    )
    captured: dict[str, object] = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return {"rows": [{"channel_count": 2, "salary": "SALARY-CANARY"}]}

    def fake_post(url: str, **kwargs: object) -> FakeResponse:
        captured.update({"url": url, **kwargs})
        return FakeResponse()

    monkeypatch.setattr(
        http_module.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(2, 1, 6, "", ("8.8.8.8", 443))],
    )
    monkeypatch.setattr(http_module.httpx, "post", fake_post)
    adapter = HttpApiAdapter(
        {
            "base_url": "https://api.example.test",
            "endpoint": "/semantic-query",
            "allowed_hosts": ["api.example.test"],
        }
    )

    result = adapter.execute(plan)

    assert result.rows == [{"channel_count": 2}]
    assert captured["follow_redirects"] is False
    assert "salary" not in result.model_dump_json().casefold()


def test_file_adapter_filters_raw_columns_and_clickhouse_fails_closed(channel_catalog) -> None:
    plan = plan_query(
        channel_catalog["member"],
        SemanticQuery(
            dataset_id=channel_catalog["dataset"].id,
            metrics=["channel_count"],
            filters=[{"field": "status", "operator": "eq", "value": "active"}],
        ),
    )

    class Body:
        def read(self, size: int) -> bytes:
            del size
            return b'id,status,salary\n1,active,SALARY-CANARY\n2,inactive,SECRET\n'

    class S3:
        def get_object(self, **kwargs: str) -> dict[str, object]:
            assert kwargs == {"Bucket": "safe", "Key": "channels.csv"}
            return {"Body": Body()}

    result = FileAdapter(
        {"bucket": "safe", "object_key": "channels.csv", "format": "csv"},
        s3_client=S3(),
    ).execute(plan)

    assert result.rows == [{"channel_count": 1}]
    assert "SALARY-CANARY" not in result.model_dump_json()
    with pytest.raises(AdapterUnavailable, match="not configured"):
        ClickHouseAdapter({}).execute(plan)


def test_result_builder_enforces_row_and_byte_caps(channel_catalog) -> None:
    plan = plan_query(
        channel_catalog["member"],
        SemanticQuery(
            dataset_id=channel_catalog["dataset"].id,
            metrics=["channel_count"],
            dimensions=["platform"],
            limit=10,
        ),
    )
    one_row_plan = plan.model_copy(update={"limit": 1})
    row_limited = build_result(
        [
            {"channel_count": 1, "platform": "youtube"},
            {"channel_count": 1, "platform": "telegram"},
        ],
        one_row_plan,
    )
    byte_limited = build_result(
        [{"channel_count": 1, "platform": "x" * 2_000}],
        plan.model_copy(update={"byte_limit": 1024}),
    )

    assert row_limited.row_count == 1
    assert row_limited.truncated is True
    assert byte_limited.rows == []
    assert byte_limited.truncated is True


def test_credential_files_cannot_escape_dedicated_secret_root(tmp_path, monkeypatch) -> None:
    secret_root = tmp_path / "data-sources"
    secret_root.mkdir()
    allowed = secret_root / "channels-api"
    allowed.write_text("synthetic", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.write_text("PASSWORD-CANARY", encoding="utf-8")
    monkeypatch.setenv("DATA_SOURCE_SECRET_ROOT", str(secret_root))

    assert validated_credential_path(str(allowed)) == allowed
    with pytest.raises(AdapterUnavailable, match="credentials unavailable"):
        validated_credential_path(str(outside))


def test_superset_adapter_logs_in_and_returns_only_planned_fields(
    channel_catalog, monkeypatch
) -> None:
    import apps.catalog.adapters.http_api as http_module

    plan = plan_query(
        channel_catalog["member"],
        SemanticQuery.model_validate(
            {
                "dataset_id": channel_catalog["dataset"].id,
                "metrics": ["channel_count"],
                "filters": [
                    {"field": "platform", "operator": "eq", "value": "youtube"},
                    {"field": "status", "operator": "neq", "value": "inactive"},
                ],
            }
        ),
    )
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/api/v1/security/login":
            assert json.loads(request.content) == {
                "username": "synthetic-admin",
                "password": "SYNTHETIC-PASSWORD-CANARY",
                "provider": "db",
                "refresh": True,
            }
            return httpx.Response(200, json={"access_token": "SYNTHETIC-TOKEN-CANARY"})
        if request.url.path == "/api/v1/security/csrf_token/":
            assert request.headers["authorization"] == "Bearer SYNTHETIC-TOKEN-CANARY"
            return httpx.Response(200, json={"result": "SYNTHETIC-CSRF-CANARY"})
        assert request.url.path == "/api/v1/chart/data"
        assert request.headers["authorization"] == "Bearer SYNTHETIC-TOKEN-CANARY"
        assert request.headers["x-csrftoken"] == "SYNTHETIC-CSRF-CANARY"
        payload = json.loads(request.content)
        assert payload["datasource"] == {"id": 57, "type": "table"}
        query = payload["queries"][0]
        assert query["columns"] == []
        assert query["filters"] == [
            {"col": "platform", "op": "==", "val": "youtube"},
            {"col": "status", "op": "!=", "val": "inactive"},
        ]
        assert query["metrics"][0]["column"] == {"column_name": "id"}
        assert query["metrics"][0]["aggregate"] == "COUNT"
        assert query["metrics"][0]["label"] == "channel_count"
        return httpx.Response(
            200,
            json={
                "result": [
                    {
                        "status": "success",
                        "data": [
                            {
                                "channel_count": 2,
                                "salary": "SALARY-CANARY",
                                "password": "PASSWORD-CANARY",
                            }
                        ],
                        "query": "SELECT SECRET-SQL-CANARY",
                    }
                ]
            },
        )

    monkeypatch.setattr(
        http_module.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(2, 1, 6, "", ("8.8.8.8", 443))],
    )
    adapter = SupersetAdapter(
        {
            "base_url": "https://bi.example.test",
            "allowed_hosts": ["bi.example.test"],
            "approved_datasets": {"channels": 57},
        },
        json.dumps(
            {
                "username": "synthetic-admin",
                "password": "SYNTHETIC-PASSWORD-CANARY",
                "provider": "db",
                "refresh": True,
            }
        ),
        transport=httpx.MockTransport(handle),
    )

    result = adapter.execute(plan)

    assert [request.url.path for request in requests] == [
        "/api/v1/security/login",
        "/api/v1/security/csrf_token/",
        "/api/v1/chart/data",
    ]
    assert result.rows == [{"channel_count": 2}]
    serialized = result.model_dump_json()
    assert "SALARY-CANARY" not in serialized
    assert "PASSWORD-CANARY" not in serialized
    assert "SECRET-SQL-CANARY" not in serialized


def test_superset_adapter_groups_dimensions_and_maps_semantic_names(
    channel_catalog, monkeypatch
) -> None:
    import apps.catalog.adapters.http_api as http_module

    plan = plan_query(
        channel_catalog["member"],
        SemanticQuery(
            dataset_id=channel_catalog["dataset"].id,
            metrics=["channel_count"],
            dimensions=["channel_name"],
        ),
    )
    plan = plan.model_copy(
        update={
            "projections": [
                item.model_copy(update={"source_name": "name"})
                if item.name == "channel_name"
                else item
                for item in plan.projections
            ]
        }
    )

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/login"):
            return httpx.Response(200, json={"access_token": "token"})
        if request.url.path.endswith("/csrf_token/"):
            return httpx.Response(200, json={"result": "csrf"})
        payload = json.loads(request.content)
        assert payload["queries"][0]["columns"] == ["name"]
        return httpx.Response(
            200,
            json={
                "result": [
                    {
                        "status": "success",
                        "data": [{"name": "Synthetic channel", "channel_count": 4}],
                    }
                ]
            },
        )

    monkeypatch.setattr(
        http_module.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(2, 1, 6, "", ("8.8.8.8", 443))],
    )
    adapter = SupersetAdapter(
        {
            "base_url": "https://bi.example.test",
            "allowed_hosts": ["bi.example.test"],
            "approved_datasets": {"channels": 57},
        },
        '{"username":"user","password":"synthetic","provider":"db","refresh":true}',
        transport=httpx.MockTransport(handle),
    )

    result = adapter.execute(plan)

    assert result.rows == [{"channel_count": 4, "channel_name": "S••••••••l"}]


@pytest.mark.parametrize(
    ("credential", "config", "error"),
    [
        ("not-json", {"approved_datasets": {"channels": 57}}, "credentials unavailable"),
        (
            '{"username":"user","password":"synthetic","provider":"db","refresh":true}',
            {"approved_datasets": {"different_dataset": 57}},
            "dataset is not approved",
        ),
    ],
)
def test_superset_adapter_fails_closed_before_network(
    channel_catalog, credential, config, error
) -> None:
    plan = plan_query(
        channel_catalog["member"],
        SemanticQuery(dataset_id=channel_catalog["dataset"].id, metrics=["channel_count"]),
    )
    adapter = SupersetAdapter(
        {
            "base_url": "https://bi.example.test",
            "allowed_hosts": ["bi.example.test"],
            **config,
        },
        credential,
        transport=httpx.MockTransport(
            lambda request: pytest.fail(f"unexpected network call: {request.url}")
        ),
    )

    with pytest.raises(AdapterUnavailable, match=error):
        adapter.execute(plan)


def test_superset_adapter_rejects_source_metadata_as_rows(channel_catalog, monkeypatch) -> None:
    import apps.catalog.adapters.http_api as http_module

    plan = plan_query(
        channel_catalog["member"],
        SemanticQuery(dataset_id=channel_catalog["dataset"].id, metrics=["channel_count"]),
    )

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/login"):
            return httpx.Response(200, json={"access_token": "token"})
        if request.url.path.endswith("/csrf_token/"):
            return httpx.Response(200, json={"result": "csrf"})
        return httpx.Response(
            200,
            json={"result": [{"status": "success", "data": "not-rows", "query": "SECRET"}]},
        )

    monkeypatch.setattr(
        http_module.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(2, 1, 6, "", ("8.8.8.8", 443))],
    )
    adapter = SupersetAdapter(
        {
            "base_url": "https://bi.example.test",
            "allowed_hosts": ["bi.example.test"],
            "approved_datasets": {"channels": 57},
        },
        '{"username":"user","password":"synthetic","provider":"db","refresh":true}',
        transport=httpx.MockTransport(handle),
    )

    with pytest.raises(AdapterResultInvalid, match="invalid rows"):
        adapter.execute(plan)


def test_superset_adapter_enforces_configured_rolling_day_window(
    channel_catalog, monkeypatch
) -> None:
    import apps.catalog.adapters.http_api as http_module
    import apps.catalog.adapters.superset as superset_module

    plan = plan_query(
        channel_catalog["member"],
        SemanticQuery(dataset_id=channel_catalog["dataset"].id, metrics=["channel_count"]),
    ).model_copy(update={"source_identifier": "youtube_active_30d"})
    today = datetime(2026, 8, 11, tzinfo=UTC).date()

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/login"):
            return httpx.Response(200, json={"access_token": "token"})
        if request.url.path.endswith("/csrf_token/"):
            return httpx.Response(200, json={"result": "csrf"})
        payload = json.loads(request.content)
        assert payload["queries"][0]["filters"] == [
            {"col": "date_parsed", "op": ">=", "val": (today - timedelta(days=29)).isoformat()},
            {"col": "date_parsed", "op": "<", "val": (today + timedelta(days=1)).isoformat()},
        ]
        return httpx.Response(
            200,
            json={"result": [{"status": "success", "data": [{"channel_count": 42}]}]},
        )

    monkeypatch.setattr(
        http_module.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(2, 1, 6, "", ("8.8.8.8", 443))],
    )
    monkeypatch.setattr(superset_module, "_utc_today", lambda: today, raising=False)
    adapter = SupersetAdapter(
        {
            "base_url": "https://bi.example.test",
            "allowed_hosts": ["bi.example.test"],
            "approved_datasets": {
                "youtube_active_30d": {
                    "id": 57,
                    "rolling_days": {"column": "date_parsed", "days": 30},
                }
            },
        },
        '{"username":"user","password":"synthetic","provider":"db","refresh":true}',
        transport=httpx.MockTransport(handle),
    )

    result = adapter.execute(plan)

    assert result.rows == [{"channel_count": 42}]
