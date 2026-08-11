from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from apps.catalog.adapters.postgres import PostgresAdapter
from apps.catalog.query_schema import PlannedFilter, PlannedProjection, QueryPlan

pytestmark = pytest.mark.integration


def _environment(name: str) -> str:
    value = os.environ.get(name)
    if value is None:
        pytest.skip(f"{name} is required")
    return value


def test_readonly_postgres_adapter_parameterizes_values_and_returns_allowlisted_fields(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin_url = _environment("FBM_TEST_ADMIN_DATABASE_URL")
    readonly_url = _environment("FBM_TEST_READONLY_ADAPTER_DATABASE_URL")
    schema = f"adapter_{uuid4().hex[:12]}"
    credential = tmp_path / "readonly-url"
    credential.write_text(readonly_url, encoding="utf-8")
    credential.chmod(0o600)
    monkeypatch.setenv("DATA_SOURCE_SECRET_ROOT", str(tmp_path))
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f'CREATE SCHEMA "{schema}"')
        admin.execute(
            f'CREATE TABLE "{schema}".channels '
            "(id integer PRIMARY KEY, platform text, status text, private_salary text)"
        )
        admin.execute(
            f'INSERT INTO "{schema}".channels VALUES '  # noqa: S608 - generated identifier
            "(1, 'youtube', 'active', 'SALARY-CANARY'), "
            "(2, 'youtube', 'active', 'SALARY-CANARY'), "
            "(3, 'youtube', 'inactive', 'SALARY-CANARY')"
        )
        admin.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO fbm_readonly_adapter')
        admin.execute(
            f'GRANT SELECT ON "{schema}".channels TO fbm_readonly_adapter'
        )
    plan = QueryPlan(
        dataset_id=uuid4(),
        source_id=uuid4(),
        adapter_type="POSTGRES",
        source_identifier=f"{schema}.channels",
        projections=[
            PlannedProjection(
                name="channel_count",
                source_name="id",
                kind="METRIC",
                aggregation="COUNT",
                masking="NONE",
            )
        ],
        filters=[
            PlannedFilter(
                name="status",
                source_name="status",
                operator="eq",
                value="active",
            )
        ],
        order_by=[],
        limit=10,
        byte_limit=10_000,
        statement_timeout_ms=2_000,
        execution_mode="SYNC",
        query_hash="0" * 64,
    )
    try:
        result = PostgresAdapter({}, str(credential)).execute(plan)
        assert result.rows == [{"channel_count": 2}]
        assert "SALARY-CANARY" not in result.model_dump_json()
        with psycopg.connect(readonly_url) as reader:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                reader.execute(f'DELETE FROM "{schema}".channels')  # noqa: S608
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f'DROP SCHEMA "{schema}" CASCADE')
