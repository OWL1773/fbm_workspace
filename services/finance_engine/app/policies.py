from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class FinancePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    contributor_threshold: int = Field(default=3, ge=3, le=100)
    rounding_step: Decimal = Field(default=Decimal("25000"), gt=0)
    minimum_fraction: Decimal = Field(default=Decimal("0.05"), ge=Decimal("0.05"), le=1)
    max_team_queries_per_hour: int = Field(default=20, ge=1, le=1_000)
    near_identical_limit: int = Field(default=5, ge=2, le=100)
