from __future__ import annotations

import os
import secrets
from datetime import date
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest
from app.repositories import PostgresFinanceRepository
from app.service import CreateSnapshotCommand, FinanceService

pytestmark = pytest.mark.integration


def _finance_url() -> str:
    value = os.environ.get("FBM_TEST_FINANCE_DATABASE_URL")
    if value is None:
        pytest.skip("FBM_TEST_FINANCE_DATABASE_URL is required")
    return value


def test_postgres_finance_round_trip_keeps_private_canaries_encrypted() -> None:
    database_url = _finance_url()
    master_key = secrets.token_bytes(32)
    repository = PostgresFinanceRepository(database_url)
    version = repository.rotate_envelope_key(master_key)
    service = FinanceService(master_key, repository)
    command = CreateSnapshotCommand(
        product_id=uuid4(),
        period=date(2026, 8, 1),
        labor_total=Decimal("876543.21"),
        resource_total=Decimal("123456.79"),
        contributor_count=4,
        actor_user_id=uuid4(),
        reason="encrypted integration close",
    )

    draft = service.create_draft(command)
    repository.approve_snapshot(draft.id)
    team = service.get_team_summary(
        actor_user_id=uuid4(),
        product_id=command.product_id,
        period=command.period,
    )
    owner = service.get_owner_result(draft.id)

    assert draft.encrypted.key_version == version
    assert owner.exact_total == Decimal("1000000.00")
    assert set(team.model_dump()) == {"estimate_id", "summary"}
    with psycopg.connect(database_url) as db:
        row = db.execute(
            "SELECT ciphertext FROM finance.cost_snapshot WHERE id = %s", (draft.id,)
        ).fetchone()
    assert row is not None
    ciphertext = bytes(row[0])
    for canary in (b"876543.21", b"123456.79", b"1000000.00"):
        assert canary not in ciphertext
