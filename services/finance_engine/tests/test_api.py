from __future__ import annotations

import json
import logging
from datetime import date
from decimal import Decimal
from uuid import uuid4

from app.api import create_app
from app.crypto import create_envelope_key
from app.policies import FinancePolicy
from app.repositories import InMemoryFinanceRepository
from app.service import CreateSnapshotCommand, FinanceService
from fastapi.testclient import TestClient

INTERNAL_TOKEN = "synthetic-internal-token-that-is-long-enough"


def _client(*, near_limit: int = 5) -> tuple[TestClient, CreateSnapshotCommand]:
    master_key = bytes(range(32))
    repository = InMemoryFinanceRepository(
        FinancePolicy(id=uuid4(), near_identical_limit=near_limit)
    )
    repository.add_envelope_key(create_envelope_key(master_key, version=1))
    service = FinanceService(master_key, repository)
    command = CreateSnapshotCommand(
        product_id=uuid4(),
        period=date(2026, 7, 1),
        labor_total=Decimal("876543.21"),
        resource_total=Decimal("123456.79"),
        contributor_count=4,
        actor_user_id=uuid4(),
        reason="synthetic close",
    )
    draft = service.create_draft(command)
    repository.approve_snapshot(draft.id)
    return TestClient(create_app(service=service, internal_token=INTERNAL_TOKEN)), command


def test_team_endpoint_is_authenticated_and_never_serializes_private_values(
    caplog,
) -> None:
    client, command = _client()
    payload = {
        "actor_user_id": str(uuid4()),
        "product_id": str(command.product_id),
        "period": command.period.isoformat(),
    }

    assert client.post("/internal/v1/estimates/calculate-team", json=payload).status_code == 401
    with caplog.at_level(logging.INFO):
        response = client.post(
            "/internal/v1/estimates/calculate-team",
            json=payload,
            headers={"Authorization": f"Bearer {INTERNAL_TOKEN}"},
        )

    assert response.status_code == 200
    serialized = json.dumps(response.json(), sort_keys=True)
    assert set(response.json()) == {"estimate_id", "summary"}
    assert set(response.json()["summary"]) == {
        "product_id",
        "period",
        "cost_min",
        "cost_max",
        "currency",
        "policy_version",
    }
    for forbidden in ("876543.21", "123456.79", "exact", "labor", "salary", "rate"):
        assert forbidden not in serialized.casefold()
        assert forbidden not in caplog.text.casefold()


def test_owner_endpoint_is_a_physically_separate_response() -> None:
    client, command = _client()
    team = client.post(
        "/internal/v1/estimates/calculate-team",
        json={
            "actor_user_id": str(uuid4()),
            "product_id": str(command.product_id),
            "period": command.period.isoformat(),
        },
        headers={"Authorization": f"Bearer {INTERNAL_TOKEN}"},
    ).json()

    response = client.post(
        f"/internal/v1/estimates/{team['estimate_id']}/owner-result",
        headers={"Authorization": f"Bearer {INTERNAL_TOKEN}"},
    )

    assert response.status_code == 200
    assert response.json()["exact_total"] == "1000000.00"
    assert "salary" not in response.text.casefold()
    assert "rate" not in response.text.casefold()


def test_differential_probe_returns_only_generic_rate_limit() -> None:
    client, command = _client(near_limit=2)
    payload = {
        "actor_user_id": str(uuid4()),
        "product_id": str(command.product_id),
        "period": command.period.isoformat(),
    }
    headers = {"Authorization": f"Bearer {INTERNAL_TOKEN}"}

    assert client.post(
        "/internal/v1/estimates/calculate-team", json=payload, headers=headers
    ).status_code == 200
    assert client.post(
        "/internal/v1/estimates/calculate-team", json=payload, headers=headers
    ).status_code == 200
    response = client.post(
        "/internal/v1/estimates/calculate-team", json=payload, headers=headers
    )

    assert response.status_code == 429
    assert response.json() == {"detail": "finance query temporarily unavailable"}
