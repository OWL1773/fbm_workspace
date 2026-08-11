from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from app.calculator import SummarySuppressed, build_owner_result, build_team_cost_summary
from app.policies import FinancePolicy
from app.private_types import PrivateCostSnapshot
from fbm_common.finance_dto import TeamCostSummary


def _policy() -> FinancePolicy:
    return FinancePolicy(
        id=uuid4(),
        contributor_threshold=3,
        rounding_step=Decimal("25000"),
        minimum_fraction=Decimal("0.05"),
        max_team_queries_per_hour=20,
        near_identical_limit=5,
    )


def _snapshot(
    policy: FinancePolicy,
    *,
    labor: str = "350000",
    resources: str = "70000",
    contributors: int = 4,
    period: date = date(2026, 7, 1),
) -> PrivateCostSnapshot:
    return PrivateCostSnapshot(
        id=uuid4(),
        product_id=uuid4(),
        period=period,
        labor_total=Decimal(labor),
        resource_total=Decimal(resources),
        contributor_count=contributors,
        currency="RUB",
        policy_version=policy.id,
    )


def test_team_range_is_outward_rounded_and_has_no_private_breakdown() -> None:
    policy = _policy()
    snapshot = _snapshot(policy)

    summary = build_team_cost_summary(snapshot, policy)

    assert summary.cost_min == Decimal("375000")
    assert summary.cost_max == Decimal("450000")
    assert set(TeamCostSummary.model_fields) == {
        "product_id",
        "period",
        "cost_min",
        "cost_max",
        "currency",
        "policy_version",
    }


def test_large_total_uses_minimum_ten_percent_band() -> None:
    policy = _policy()
    snapshot = _snapshot(policy, labor="1800000", resources="200000")

    summary = build_team_cost_summary(snapshot, policy)

    assert summary.cost_min == Decimal("1900000")
    assert summary.cost_max == Decimal("2100000")


def test_small_contributor_group_and_non_monthly_snapshot_are_denied() -> None:
    policy = _policy()

    with pytest.raises(SummarySuppressed, match="contributors"):
        build_team_cost_summary(_snapshot(policy, contributors=2), policy)
    with pytest.raises(SummarySuppressed, match="month"):
        build_team_cost_summary(
            _snapshot(policy, period=date(2026, 7, 15)),
            policy,
        )


def test_nearby_totals_do_not_reveal_the_hidden_difference_by_subtraction() -> None:
    policy = _policy()
    first = build_team_cost_summary(
        _snapshot(policy, labor="350000", resources="70000"), policy
    )
    second = build_team_cost_summary(
        _snapshot(policy, labor="360000", resources="70000"), policy
    )

    assert max(first.cost_min, second.cost_min) < min(first.cost_max, second.cost_max)
    assert second.cost_min - first.cost_min != Decimal("10000")
    assert second.cost_max - first.cost_max != Decimal("10000")


def test_owner_result_contains_exact_aggregates_but_no_individual_rates() -> None:
    policy = _policy()
    snapshot = _snapshot(policy)

    result = build_owner_result(snapshot)

    assert result.exact_total == Decimal("420000")
    assert result.labor_total == Decimal("350000")
    assert "salary" not in str(result.model_dump()).casefold()
    assert "rate" not in str(result.model_dump()).casefold()
