from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from fbm_common.finance_dto import TeamCostSummary

from .policies import FinancePolicy
from .private_types import OwnerEstimateResult, PrivateCostSnapshot


class SummarySuppressed(ValueError):
    """The private snapshot cannot safely produce a team-visible result."""


def _floor_to_step(value: Decimal, step: Decimal) -> Decimal:
    return (value / step).to_integral_value(rounding=ROUND_FLOOR) * step


def _ceil_to_step(value: Decimal, step: Decimal) -> Decimal:
    return (value / step).to_integral_value(rounding=ROUND_CEILING) * step


def build_team_cost_summary(
    snapshot: PrivateCostSnapshot, policy: FinancePolicy
) -> TeamCostSummary:
    if snapshot.policy_version != policy.id:
        raise SummarySuppressed("snapshot policy version is unavailable")
    if snapshot.period.day != 1:
        raise SummarySuppressed("snapshot must represent a closed calendar month")
    if snapshot.contributor_count < policy.contributor_threshold:
        raise SummarySuppressed("not enough hidden contributors for a safe summary")

    exact_total = snapshot.exact_total
    half_width = max(policy.rounding_step, exact_total * policy.minimum_fraction)
    lower = _floor_to_step(max(Decimal(0), exact_total - half_width), policy.rounding_step)
    upper = _ceil_to_step(exact_total + half_width, policy.rounding_step)
    minimum_width = policy.rounding_step * 2
    if upper - lower < minimum_width:
        upper = lower + minimum_width
    return TeamCostSummary(
        product_id=snapshot.product_id,
        period=snapshot.period,
        cost_min=lower,
        cost_max=upper,
        currency=snapshot.currency,
        policy_version=policy.id,
    )


def build_owner_result(snapshot: PrivateCostSnapshot) -> OwnerEstimateResult:
    return OwnerEstimateResult(
        estimate_id=snapshot.id,
        product_id=snapshot.product_id,
        period=snapshot.period,
        exact_total=snapshot.exact_total,
        labor_total=snapshot.labor_total,
        resource_total=snapshot.resource_total,
        contributor_count=snapshot.contributor_count,
        currency=snapshot.currency,
        policy_version=snapshot.policy_version,
    )
