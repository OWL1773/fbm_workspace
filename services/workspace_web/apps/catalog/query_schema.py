from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

type SemanticScalar = str | int | Decimal | bool | date | datetime | None
type SemanticValue = SemanticScalar | list[str] | list[int] | list[Decimal]


class SemanticFilter(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    field: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    operator: Literal[
        "eq", "neq", "gt", "gte", "lt", "lte", "in", "contains", "starts_with", "is_null"
    ]
    value: SemanticValue = None

    @field_validator("value")
    @classmethod
    def cap_list_value(cls, value: SemanticValue) -> SemanticValue:
        if isinstance(value, list) and (not value or len(value) > 100):
            raise ValueError("filter list must contain between 1 and 100 values")
        values = value if isinstance(value, list) else [value]
        if any(isinstance(item, str) and len(item) > 500 for item in values):
            raise ValueError("filter text is too long")
        return value


class SemanticOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    field: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    direction: Literal["asc", "desc"] = "asc"


class SemanticQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    metrics: list[str] = Field(min_length=1, max_length=10)
    dimensions: list[str] = Field(default_factory=list, max_length=10)
    filters: list[SemanticFilter] = Field(default_factory=list, max_length=25)
    order_by: list[SemanticOrder] = Field(default_factory=list, max_length=5)
    limit: int = Field(default=100, ge=1, le=1000)

    @field_validator("metrics", "dimensions")
    @classmethod
    def validate_names(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("semantic fields must be unique")
        for value in values:
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", value):
                raise ValueError("invalid semantic field")
        return values


class PlannedProjection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    source_name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    kind: Literal["METRIC", "DIMENSION"]
    aggregation: Literal["NONE", "COUNT", "COUNT_DISTINCT", "SUM", "AVG", "MIN", "MAX"]
    masking: Literal["NONE", "PARTIAL", "HASH"]


class PlannedFilter(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    source_name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    operator: Literal[
        "eq", "neq", "gt", "gte", "lt", "lte", "in", "contains", "starts_with", "is_null"
    ]
    value: SemanticValue


class PlannedOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    direction: Literal["asc", "desc"]


class QueryPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    source_id: UUID
    adapter_type: Literal["MOCK", "HTTP_API", "POSTGRES", "SUPERSET", "FILE", "CLICKHOUSE"]
    source_identifier: str = Field(
        pattern=r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$"
    )
    projections: list[PlannedProjection] = Field(min_length=1, max_length=20)
    filters: list[PlannedFilter] = Field(default_factory=list, max_length=25)
    order_by: list[PlannedOrder] = Field(default_factory=list, max_length=5)
    limit: int = Field(ge=1, le=1000)
    byte_limit: int = Field(ge=1024, le=50_000_000)
    statement_timeout_ms: int = Field(ge=100, le=60_000)
    execution_mode: Literal["SYNC", "ASYNC"]
    query_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class QueryResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["COMPLETED", "QUEUED"] = "COMPLETED"
    columns: list[str]
    rows: list[dict[str, object]]
    row_count: int = Field(ge=0)
    byte_count: int = Field(ge=0)
    truncated: bool = False
    watermark: str = ""
    job_id: UUID | None = None
