from __future__ import annotations

import hashlib
import json
from typing import Literal, cast

from apps.accounts.models import User

from .models import Dataset, DatasetField
from .permissions import can_use_dataset, field_is_allowed
from .query_schema import (
    PlannedFilter,
    PlannedOrder,
    PlannedProjection,
    QueryPlan,
    SemanticQuery,
)


class QueryDenied(PermissionError):
    pass


def _projection(field: DatasetField) -> PlannedProjection:
    return PlannedProjection(
        name=field.name,
        source_name=field.source_name,
        kind=cast(Literal["METRIC", "DIMENSION"], field.kind),
        aggregation=cast(
            Literal["NONE", "COUNT", "COUNT_DISTINCT", "SUM", "AVG", "MIN", "MAX"],
            field.aggregation,
        ),
        masking=cast(Literal["NONE", "PARTIAL", "HASH"], field.masking),
    )


def plan_query(actor: User, query: SemanticQuery) -> QueryPlan:
    try:
        dataset = Dataset.objects.select_related("source").get(pk=query.dataset_id)
    except Dataset.DoesNotExist as exc:
        raise QueryDenied("dataset unavailable") from exc
    if not can_use_dataset(actor, dataset, "dataset.query"):
        raise QueryDenied("dataset unavailable")
    fields = {field.name: field for field in dataset.fields.all()}

    projections: list[PlannedProjection] = []
    for name, expected_kind in [
        *((name, DatasetField.Kind.METRIC) for name in query.metrics),
        *((name, DatasetField.Kind.DIMENSION) for name in query.dimensions),
    ]:
        field = fields.get(name)
        if (
            field is None
            or field.kind != expected_kind
            or not field_is_allowed(actor, dataset, field)
        ):
            raise QueryDenied("field unavailable")
        projections.append(_projection(field))

    planned_filters: list[PlannedFilter] = []
    for filter_request in query.filters:
        field = fields.get(filter_request.field)
        if (
            field is None
            or not field.filterable
            or not field_is_allowed(actor, dataset, field, for_filter=True)
        ):
            raise QueryDenied("field unavailable")
        if filter_request.operator == "in" and not isinstance(filter_request.value, list):
            raise QueryDenied("invalid filter")
        if filter_request.operator != "in" and isinstance(filter_request.value, list):
            raise QueryDenied("invalid filter")
        if filter_request.operator == "is_null" and not isinstance(
            filter_request.value, (bool, type(None))
        ):
            raise QueryDenied("invalid filter")
        planned_filters.append(
            PlannedFilter(
                name=field.name,
                source_name=field.source_name,
                operator=filter_request.operator,
                value=filter_request.value,
            )
        )

    output_names = {projection.name for projection in projections}
    orders: list[PlannedOrder] = []
    for order_request in query.order_by:
        field = fields.get(order_request.field)
        if (
            field is None
            or order_request.field not in output_names
            or not field.sortable
            or not field_is_allowed(actor, dataset, field)
        ):
            raise QueryDenied("order field unavailable")
        orders.append(PlannedOrder(name=field.name, direction=order_request.direction))

    limit = min(query.limit, dataset.max_result_rows)
    canonical = json.dumps(
        query.model_dump(mode="json"),
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )
    return QueryPlan(
        dataset_id=dataset.id,
        source_id=dataset.source_id,
        adapter_type=cast(
            Literal["MOCK", "HTTP_API", "POSTGRES", "SUPERSET", "FILE", "CLICKHOUSE"],
            dataset.source.adapter_type,
        ),
        source_identifier=dataset.source_identifier,
        projections=projections,
        filters=planned_filters,
        order_by=orders,
        limit=limit,
        byte_limit=dataset.max_result_bytes,
        statement_timeout_ms=dataset.statement_timeout_ms,
        execution_mode="SYNC" if limit <= dataset.sync_row_limit else "ASYNC",
        query_hash=hashlib.sha256(canonical.encode()).hexdigest(),
    )
