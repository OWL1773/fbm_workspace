from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from decimal import Decimal

from ..query_schema import PlannedFilter, PlannedProjection, QueryPlan, QueryResult
from .base import AdapterResultInvalid, build_result


def _matches(row: Mapping[str, object], item: PlannedFilter) -> bool:
    current = row.get(item.source_name)
    expected = item.value
    match item.operator:
        case "eq":
            return current == expected
        case "neq":
            return current != expected
        case "gt":
            return current is not None and expected is not None and current > expected  # type: ignore[operator]
        case "gte":
            return current is not None and expected is not None and current >= expected  # type: ignore[operator]
        case "lt":
            return current is not None and expected is not None and current < expected  # type: ignore[operator]
        case "lte":
            return current is not None and expected is not None and current <= expected  # type: ignore[operator]
        case "in":
            return isinstance(expected, list) and current in expected
        case "contains":
            return isinstance(current, str) and isinstance(expected, str) and expected in current
        case "starts_with":
            return (
                isinstance(current, str)
                and isinstance(expected, str)
                and current.startswith(expected)
            )
        case "is_null":
            return (current is None) is (expected is not False)
        case _:
            raise AdapterResultInvalid("unsupported filter")


def _aggregate(rows: list[Mapping[str, object]], projection: PlannedProjection) -> object:
    values = [row.get(projection.source_name) for row in rows]
    non_null = [value for value in values if value is not None]
    match projection.aggregation:
        case "COUNT":
            return len(non_null)
        case "COUNT_DISTINCT":
            return len({str(value) for value in non_null})
        case "SUM":
            return sum((Decimal(str(value)) for value in non_null), Decimal(0))
        case "AVG":
            if not non_null:
                return None
            return sum((Decimal(str(value)) for value in non_null), Decimal(0)) / len(non_null)
        case "MIN":
            return _extreme(non_null, largest=False)
        case "MAX":
            return _extreme(non_null, largest=True)
        case _:
            raise AdapterResultInvalid("metric requires an approved aggregation")


def _extreme(values: list[object], *, largest: bool) -> object:
    if not values:
        return None
    if all(isinstance(value, (int, float, Decimal)) for value in values):
        comparable = [Decimal(str(value)) for value in values]
        return max(comparable) if largest else min(comparable)
    if all(isinstance(value, str) for value in values):
        strings = [str(value) for value in values]
        return max(strings) if largest else min(strings)
    raise AdapterResultInvalid("metric values are not comparable")


def execute_rows(rows: Iterable[Mapping[str, object]], plan: QueryPlan) -> QueryResult:
    filtered = [row for row in rows if all(_matches(row, item) for item in plan.filters)]
    dimensions = [item for item in plan.projections if item.kind == "DIMENSION"]
    metrics = [item for item in plan.projections if item.kind == "METRIC"]
    groups: dict[tuple[object, ...], list[Mapping[str, object]]] = defaultdict(list)
    if dimensions:
        for row in filtered:
            groups[tuple(row.get(item.source_name) for item in dimensions)].append(row)
    else:
        groups[()] = filtered
    output: list[dict[str, object]] = []
    for key, grouped_rows in groups.items():
        result_row: dict[str, object] = {
            item.name: key[index] for index, item in enumerate(dimensions)
        }
        result_row.update({item.name: _aggregate(grouped_rows, item) for item in metrics})
        output.append(result_row)
    for order in reversed(plan.order_by):
        output.sort(
            key=lambda row: (row.get(order.name) is None, str(row.get(order.name))),
            reverse=order.direction == "desc",
        )
    return build_result(output, plan)


class MockAdapter:
    def __init__(self, config: Mapping[str, object]) -> None:
        raw_rows = config.get("rows", [])
        if not isinstance(raw_rows, list) or not all(isinstance(row, dict) for row in raw_rows):
            raise AdapterResultInvalid("mock source rows are invalid")
        self._rows = raw_rows

    def execute(self, plan: QueryPlan) -> QueryResult:
        return execute_rows(self._rows, plan)
