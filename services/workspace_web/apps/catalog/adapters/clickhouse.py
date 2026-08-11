from __future__ import annotations

from collections.abc import Mapping

from ..query_schema import QueryPlan, QueryResult
from .base import AdapterUnavailable


class ClickHouseAdapter:
    def __init__(self, config: Mapping[str, object], credential_file: str = "") -> None:
        del config, credential_file

    def execute(self, plan: QueryPlan) -> QueryResult:
        del plan
        raise AdapterUnavailable("ClickHouse adapter is not configured")
