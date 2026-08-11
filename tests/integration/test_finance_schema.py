from __future__ import annotations

import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors

pytestmark = pytest.mark.integration


def _finance_url() -> str:
    value = os.environ.get("FBM_TEST_FINANCE_DATABASE_URL")
    if value is None:
        pytest.skip("FBM_TEST_FINANCE_DATABASE_URL is required")
    return value


def test_approved_finance_snapshot_is_immutable_for_runtime_role() -> None:
    snapshot_id = uuid4()
    product_id = uuid4()
    actor_id = uuid4()
    key_version = int.from_bytes(uuid4().bytes[:4], "big") % 2_000_000_000 + 1
    with psycopg.connect(_finance_url(), autocommit=True) as db:
        policy_id = db.execute(
            "SELECT id FROM finance.policy_version ORDER BY version_no DESC LIMIT 1"
        ).fetchone()
        assert policy_id is not None
        db.execute(
            "INSERT INTO finance.data_key(version, wrap_nonce, wrapped_data_key) "
            "VALUES (%s, %s, %s)",
            (key_version, bytes(12), b"synthetic-wrapped-key"),
        )
        db.execute(
            "INSERT INTO finance.cost_snapshot "
            "(id, product_id, period, policy_version_id, key_version, nonce, ciphertext, "
            "cost_min, cost_max, currency, contributor_count, actor_user_id, reason, checksum) "
            "VALUES (%s, %s, DATE '2026-07-01', %s, %s, %s, %s, 375000, 450000, "
            "'RUB', 4, %s, 'integration test', %s)",
            (
                snapshot_id,
                product_id,
                policy_id[0],
                key_version,
                bytes(12),
                b"synthetic-ciphertext",
                actor_id,
                "0" * 64,
            ),
        )
        db.execute(
            "UPDATE finance.cost_snapshot SET status = 'APPROVED', "
            "approved_at = clock_timestamp() WHERE id = %s",
            (snapshot_id,),
        )

        with pytest.raises(errors.IntegrityConstraintViolation, match="immutable"):
            db.execute(
                "UPDATE finance.cost_snapshot SET cost_max = cost_max + 1 WHERE id = %s",
                (snapshot_id,),
            )
        with pytest.raises(errors.InsufficientPrivilege):
            db.execute("DELETE FROM finance.cost_snapshot WHERE id = %s", (snapshot_id,))
