from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

from fbm_common.finance_dto import TeamCostSummary, TeamEstimateResult


def test_team_finance_dto_has_a_closed_safe_field_set() -> None:
    summary = TeamCostSummary(
        product_id=uuid4(),
        period=date(2026, 7, 1),
        cost_min=Decimal("375000"),
        cost_max=Decimal("450000"),
        currency="RUB",
        policy_version=uuid4(),
    )
    result = TeamEstimateResult(estimate_id=uuid4(), summary=summary)

    assert set(TeamCostSummary.model_fields) == {
        "product_id",
        "period",
        "cost_min",
        "cost_max",
        "currency",
        "policy_version",
    }
    serialized = result.model_dump_json()
    for forbidden in ("exact", "labor", "salary", "rate", "resource_total"):
        assert forbidden not in serialized.casefold()
