from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from ..query_schema import PlannedProjection, QueryPlan, QueryResult
from .base import AdapterUnavailable, build_result, validated_credential_path

AGGREGATIONS: dict[str, sql.SQL] = {
    "COUNT": sql.SQL("COUNT({field})"),
    "COUNT_DISTINCT": sql.SQL("COUNT(DISTINCT {field})"),
    "SUM": sql.SQL("SUM({field})"),
    "AVG": sql.SQL("AVG({field})"),
    "MIN": sql.SQL("MIN({field})"),
    "MAX": sql.SQL("MAX({field})"),
}


def _identifier(value: str) -> sql.Identifier:
    return sql.Identifier(*value.split("."))


def _projection(item: PlannedProjection) -> sql.Composed:
    field = _identifier(item.source_name)
    if item.kind == "DIMENSION":
        expression: sql.Composable = field
    else:
        try:
            expression = AGGREGATIONS[item.aggregation].format(field=field)
        except KeyError as exc:
            raise AdapterUnavailable("unsupported approved aggregation") from exc
    return sql.SQL("{expression} AS {alias}").format(
        expression=expression,
        alias=sql.Identifier(item.name),
    )


def _like_value(value: object, *, prefix: bool) -> str:
    escaped = str(value).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%" if prefix else f"%{escaped}%"


def compile_select(plan: QueryPlan) -> tuple[sql.Composed, list[object]]:
    parameters: list[object] = []
    conditions: list[sql.Composable] = []
    for item in plan.filters:
        field = _identifier(item.source_name)
        match item.operator:
            case "eq" | "neq" | "gt" | "gte" | "lt" | "lte":
                operator = {
                    "eq": "=",
                    "neq": "<>",
                    "gt": ">",
                    "gte": ">=",
                    "lt": "<",
                    "lte": "<=",
                }[item.operator]
                conditions.append(sql.SQL("{} {} %s").format(field, sql.SQL(operator)))
                parameters.append(item.value)
            case "in":
                conditions.append(sql.SQL("{} = ANY(%s)").format(field))
                parameters.append(item.value)
            case "contains":
                conditions.append(sql.SQL("{} LIKE %s ESCAPE '\\\\'").format(field))
                parameters.append(_like_value(item.value, prefix=False))
            case "starts_with":
                conditions.append(sql.SQL("{} LIKE %s ESCAPE '\\\\'").format(field))
                parameters.append(_like_value(item.value, prefix=True))
            case "is_null":
                conditions.append(
                    sql.SQL("{} IS {}NULL").format(
                        field,
                        sql.SQL("" if item.value is not False else "NOT "),
                    )
                )
            case _:
                raise AdapterUnavailable("unsupported filter")

    dimensions = [item for item in plan.projections if item.kind == "DIMENSION"]
    statement = sql.SQL("SELECT {select} FROM {table}").format(
        select=sql.SQL(", ").join(_projection(item) for item in plan.projections),
        table=_identifier(plan.source_identifier),
    )
    if conditions:
        statement += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(conditions)
    if dimensions:
        statement += sql.SQL(" GROUP BY ") + sql.SQL(", ").join(
            _identifier(item.source_name) for item in dimensions
        )
    if plan.order_by:
        statement += sql.SQL(" ORDER BY ") + sql.SQL(", ").join(
            sql.SQL("{} {}").format(sql.Identifier(item.name), sql.SQL(item.direction.upper()))
            for item in plan.order_by
        )
    statement += sql.SQL(" LIMIT %s")
    parameters.append(plan.limit + 1)
    return statement, parameters


def _read_database_url(path: Path) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(validated_credential_path(str(path)), flags)
    except OSError as exc:
        raise AdapterUnavailable("data source credentials unavailable") from exc
    try:
        raw = os.read(descriptor, 4097)
    finally:
        os.close(descriptor)
    if len(raw) > 4096:
        raise AdapterUnavailable("data source credentials unavailable")
    url = raw.decode("utf-8").strip()
    if not url.startswith(("postgresql://", "postgres://")):
        raise AdapterUnavailable("data source credentials unavailable")
    return url


class PostgresAdapter:
    def __init__(self, config: Mapping[str, object], credential_file: str) -> None:
        del config
        self._credential_file = Path(credential_file)

    def execute(self, plan: QueryPlan) -> QueryResult:
        statement, parameters = compile_select(plan)
        try:
            with psycopg.connect(
                _read_database_url(self._credential_file),
                row_factory=dict_row,
                connect_timeout=max(1, min(10, plan.statement_timeout_ms // 1000)),
            ) as connection:
                connection.execute("SET TRANSACTION READ ONLY")
                connection.execute(
                    "SELECT set_config('statement_timeout', %s, true)",
                    (str(plan.statement_timeout_ms),),
                )
                rows = connection.execute(statement, parameters).fetchall()
        except psycopg.Error as exc:
            raise AdapterUnavailable("data source query unavailable") from exc
        return build_result(rows, plan)
