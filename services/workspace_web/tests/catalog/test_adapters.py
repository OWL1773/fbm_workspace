from __future__ import annotations

import pytest
from apps.catalog.adapters.base import AdapterUnavailable, build_result, validated_credential_path
from apps.catalog.adapters.clickhouse import ClickHouseAdapter
from apps.catalog.adapters.file import FileAdapter
from apps.catalog.adapters.http_api import HttpApiAdapter
from apps.catalog.adapters.mock import MockAdapter
from apps.catalog.adapters.postgres import compile_select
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
