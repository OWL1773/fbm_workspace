from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TeamCostSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    product_id: UUID
    period: date
    cost_min: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    cost_max: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    currency: Literal["RUB"] = "RUB"
    policy_version: UUID

    @model_validator(mode="after")
    def validate_range_and_period(self) -> Self:
        if self.period.day != 1:
            raise ValueError("period must identify a calendar month")
        if self.cost_max <= self.cost_min:
            raise ValueError("cost range must have positive width")
        return self


class TeamEstimateResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    estimate_id: UUID
    summary: TeamCostSummary
