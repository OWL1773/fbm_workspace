from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import cast

import httpx

from ..query_schema import PlannedFilter, PlannedProjection, QueryPlan, QueryResult
from .base import AdapterResultInvalid, AdapterUnavailable, build_result
from .http_api import _validated_url

_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MAX_SOURCE_RESPONSE_BYTES = 10_000_000
_FILTER_OPERATORS = {
    "eq": "==",
    "neq": "!=",
    "gt": ">",
    "gte": ">=",
    "lt": "<",
    "lte": "<=",
    "in": "IN",
}


def _credentials(raw: str) -> dict[str, object]:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        raise AdapterUnavailable("Superset credentials unavailable") from None
    if not isinstance(value, dict) or set(value) - {"username", "password", "provider", "refresh"}:
        raise AdapterUnavailable("Superset credentials unavailable")
    username = value.get("username")
    password = value.get("password")
    provider = value.get("provider", "db")
    refresh = value.get("refresh", True)
    if (
        not isinstance(username, str)
        or not username
        or not isinstance(password, str)
        or not password
        or not isinstance(provider, str)
        or not provider
        or not isinstance(refresh, bool)
    ):
        raise AdapterUnavailable("Superset credentials unavailable")
    return {
        "username": username,
        "password": password,
        "provider": provider,
        "refresh": refresh,
    }


def _utc_today() -> date:
    return datetime.now(UTC).date()


def _approved_dataset(
    config: Mapping[str, object], source_identifier: str
) -> tuple[int, list[dict[str, object]]]:
    approved = config.get("approved_datasets")
    if not isinstance(approved, dict):
        raise AdapterUnavailable("Superset dataset is not approved")
    definition = approved.get(source_identifier)
    dataset_id: object
    rolling_days: object | None
    if isinstance(definition, int) and not isinstance(definition, bool):
        dataset_id = definition
        rolling_days = None
    elif isinstance(definition, dict) and not set(definition) - {"id", "rolling_days"}:
        dataset_id = definition.get("id")
        rolling_days = definition.get("rolling_days")
    else:
        raise AdapterUnavailable("Superset dataset is not approved")
    if not isinstance(dataset_id, int) or isinstance(dataset_id, bool) or dataset_id < 1:
        raise AdapterUnavailable("Superset dataset is not approved")
    if rolling_days is None:
        return dataset_id, []
    if not isinstance(rolling_days, dict) or set(rolling_days) != {"column", "days"}:
        raise AdapterUnavailable("Superset dataset is not approved")
    column = rolling_days.get("column")
    days = rolling_days.get("days")
    if (
        not isinstance(column, str)
        or not _SAFE_IDENTIFIER.fullmatch(column)
        or not isinstance(days, int)
        or isinstance(days, bool)
        or not 1 <= days <= 366
    ):
        raise AdapterUnavailable("Superset dataset is not approved")
    today = _utc_today()
    return dataset_id, [
        {"col": column, "op": ">=", "val": (today - timedelta(days=days - 1)).isoformat()},
        {"col": column, "op": "<", "val": (today + timedelta(days=1)).isoformat()},
    ]


def _metric(projection: PlannedProjection, position: int) -> dict[str, object]:
    if projection.aggregation == "NONE" or not _SAFE_IDENTIFIER.fullmatch(projection.source_name):
        raise AdapterUnavailable("Superset query is not supported")
    return {
        "expressionType": "SIMPLE",
        "column": {"column_name": projection.source_name},
        "aggregate": projection.aggregation,
        "sqlExpression": None,
        "hasCustomLabel": True,
        "label": projection.name,
        "optionName": f"metric_{position}",
    }


def _filter(item: PlannedFilter) -> dict[str, object]:
    if not _SAFE_IDENTIFIER.fullmatch(item.source_name):
        raise AdapterUnavailable("Superset query is not supported")
    serialized_value = item.model_dump(mode="json")["value"]
    if item.operator == "contains":
        if not isinstance(serialized_value, str):
            raise AdapterUnavailable("Superset query is not supported")
        return {"col": item.source_name, "op": "LIKE", "val": f"%{serialized_value}%"}
    if item.operator == "starts_with":
        if not isinstance(serialized_value, str):
            raise AdapterUnavailable("Superset query is not supported")
        return {"col": item.source_name, "op": "LIKE", "val": f"{serialized_value}%"}
    if item.operator == "is_null":
        return {
            "col": item.source_name,
            "op": "IS NULL" if serialized_value in (True, None) else "IS NOT NULL",
            "val": None,
        }
    operator = _FILTER_OPERATORS.get(item.operator)
    if operator is None:
        raise AdapterUnavailable("Superset query is not supported")
    return {"col": item.source_name, "op": operator, "val": serialized_value}


def _query_payload(
    plan: QueryPlan,
    dataset_id: int,
    fixed_filters: list[dict[str, object]],
) -> dict[str, object]:
    if plan.order_by:
        raise AdapterUnavailable("Superset query is not supported")
    dimensions = [item for item in plan.projections if item.kind == "DIMENSION"]
    metrics = [item for item in plan.projections if item.kind == "METRIC"]
    if any(
        item.aggregation != "NONE" or not _SAFE_IDENTIFIER.fullmatch(item.source_name)
        for item in dimensions
    ):
        raise AdapterUnavailable("Superset query is not supported")
    return {
        "datasource": {"id": dataset_id, "type": "table"},
        "force": False,
        "queries": [
            {
                "time_range": "No filter",
                "granularity": None,
                "filters": [*fixed_filters, *(_filter(item) for item in plan.filters)],
                "extras": {"having": "", "where": ""},
                "applied_time_extras": {},
                "columns": [item.source_name for item in dimensions],
                "metrics": [_metric(item, position) for position, item in enumerate(metrics)],
                "orderby": [],
                "annotation_layers": [],
                "row_limit": plan.limit + 1,
                "series_limit": 0,
                "order_desc": True,
                "url_params": {},
                "custom_params": {},
                "custom_form_data": {},
            }
        ],
        "result_format": "json",
        "result_type": "full",
    }


def _response_json(response: httpx.Response) -> dict[str, object]:
    if len(response.content) > _MAX_SOURCE_RESPONSE_BYTES:
        raise AdapterResultInvalid("Superset source returned invalid result")
    try:
        value = response.json()
    except ValueError:
        raise AdapterResultInvalid("Superset source returned invalid JSON") from None
    if not isinstance(value, dict):
        raise AdapterResultInvalid("Superset source returned invalid result")
    return cast(dict[str, object], value)


class SupersetAdapter:
    def __init__(
        self,
        config: Mapping[str, object],
        credential: str = "",
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._config = config
        self._credential = credential
        self._transport = transport

    def _url(self, endpoint: str) -> str:
        return _validated_url({**self._config, "endpoint": endpoint})

    def execute(self, plan: QueryPlan) -> QueryResult:
        dataset_id, fixed_filters = _approved_dataset(self._config, plan.source_identifier)
        credentials = _credentials(self._credential)
        timeout = max(1.0, min(30.0, plan.statement_timeout_ms / 1000))
        try:
            with httpx.Client(
                transport=self._transport,
                follow_redirects=False,
                timeout=timeout,
            ) as client:
                login = client.post(self._url("/api/v1/security/login"), json=credentials)
                login.raise_for_status()
                login_payload = _response_json(login)
                access_token = login_payload.get("access_token")
                if not isinstance(access_token, str) or not access_token:
                    raise AdapterResultInvalid("Superset source returned invalid authentication")

                authorization = {"Authorization": f"Bearer {access_token}"}
                csrf = client.get(
                    self._url("/api/v1/security/csrf_token/"),
                    headers=authorization,
                )
                csrf.raise_for_status()
                csrf_payload = _response_json(csrf)
                csrf_token = csrf_payload.get("result")
                if not isinstance(csrf_token, str) or not csrf_token:
                    raise AdapterResultInvalid("Superset source returned invalid authentication")

                response = client.post(
                    self._url("/api/v1/chart/data"),
                    headers={
                        **authorization,
                        "X-CSRFToken": csrf_token,
                        "Referer": self._url("/"),
                    },
                    json=_query_payload(plan, dataset_id, fixed_filters),
                )
                response.raise_for_status()
        except httpx.HTTPError:
            raise AdapterUnavailable("Superset source unavailable") from None

        payload = _response_json(response)
        results = payload.get("result")
        if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict):
            raise AdapterResultInvalid("Superset source returned invalid result")
        result = results[0]
        rows = result.get("data")
        if result.get("status") != "success" or not isinstance(rows, list) or not all(
            isinstance(row, dict) for row in rows
        ):
            raise AdapterResultInvalid("Superset source returned invalid rows")

        normalized = [
            {
                item.name: row.get(item.name if item.kind == "METRIC" else item.source_name)
                for item in plan.projections
            }
            for row in rows[: plan.limit + 1]
        ]
        return build_result(normalized, plan)
