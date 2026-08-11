from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PrivateCostSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    product_id: UUID
    period: date
    labor_total: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    resource_total: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    contributor_count: int = Field(ge=1)
    currency: Literal["RUB"] = "RUB"
    policy_version: UUID

    @property
    def exact_total(self) -> Decimal:
        return self.labor_total + self.resource_total


class OwnerEstimateResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    estimate_id: UUID
    product_id: UUID
    period: date
    exact_total: Decimal
    labor_total: Decimal
    resource_total: Decimal
    contributor_count: int
    currency: Literal["RUB"] = "RUB"
    policy_version: UUID
