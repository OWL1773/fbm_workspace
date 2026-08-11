from __future__ import annotations

from collections.abc import Mapping

from ..query_schema import QueryPlan, QueryResult
from .base import AdapterUnavailable
from .http_api import HttpApiAdapter


class SupersetAdapter:
    def __init__(self, config: Mapping[str, object], credential: str = "") -> None:
        chart_id = config.get("approved_chart_id")
        if not isinstance(chart_id, int) or chart_id < 1:
            raise AdapterUnavailable("approved Superset chart is not configured")
        safe_config = dict(config)
        safe_config["endpoint"] = f"/api/v1/chart/{chart_id}/data/"
        self._http = HttpApiAdapter(safe_config, credential)

    def execute(self, plan: QueryPlan) -> QueryResult:
        return self._http.execute(plan)
