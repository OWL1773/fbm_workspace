from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from app.crypto import create_envelope_key
from app.policies import FinancePolicy
from app.repositories import InMemoryFinanceRepository
from app.service import (
    CreateSnapshotCommand,
    DifferentialProbeDetected,
    FinanceService,
)


def _service(*, near_limit: int = 5) -> tuple[FinanceService, InMemoryFinanceRepository]:
    master_key = bytes(range(32))
    policy = FinancePolicy(
        id=uuid4(),
        contributor_threshold=3,
        rounding_step=Decimal("25000"),
        minimum_fraction=Decimal("0.05"),
        max_team_queries_per_hour=20,
        near_identical_limit=near_limit,
    )
    repository = InMemoryFinanceRepository(policy)
    repository.add_envelope_key(create_envelope_key(master_key, version=1))
    return FinanceService(master_key, repository), repository


def _command() -> CreateSnapshotCommand:
    return CreateSnapshotCommand(
        product_id=uuid4(),
        period=date(2026, 7, 1),
        labor_total=Decimal("350000"),
        resource_total=Decimal("70000"),
        contributor_count=4,
        actor_user_id=uuid4(),
        reason="Закрытие июля",
    )


def test_snapshot_round_trip_keeps_team_and_owner_types_physically_separate() -> None:
    service, repository = _service()
    command = _command()

    draft = service.create_draft(command)
    repository.approve_snapshot(draft.id)
    team = service.get_team_summary(
        actor_user_id=uuid4(),
        product_id=command.product_id,
        period=command.period,
    )
    owner = service.get_owner_result(draft.id)

    serialized_team = team.model_dump_json()
    assert team.summary.cost_min == Decimal("375000")
    assert team.summary.cost_max == Decimal("450000")
    assert owner.exact_total == Decimal("420000")
    assert owner.labor_total == Decimal("350000")
    for forbidden in ("exact", "labor", "salary", "rate", "resource_total"):
        assert forbidden not in serialized_team.casefold()
    assert repository.raw_ciphertext(draft.id) not in {b"350000", b"70000", b"420000"}


def test_near_identical_team_queries_are_denied_and_recorded() -> None:
    service, repository = _service(near_limit=3)
    command = _command()
    draft = service.create_draft(command)
    repository.approve_snapshot(draft.id)
    actor_id = uuid4()

    for _ in range(3):
        service.get_team_summary(
            actor_user_id=actor_id,
            product_id=command.product_id,
            period=command.period,
        )

    with pytest.raises(DifferentialProbeDetected):
        service.get_team_summary(
            actor_user_id=actor_id,
            product_id=command.product_id,
            period=command.period,
        )
    assert repository.probe_count(actor_id) == 4
