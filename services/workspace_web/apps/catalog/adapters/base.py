from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Protocol

from ..query_schema import QueryPlan, QueryResult


class AdapterUnavailable(RuntimeError):
    pass


class AdapterResultInvalid(RuntimeError):
    pass


class DataSourceAdapter(Protocol):
    def execute(self, plan: QueryPlan) -> QueryResult: ...


def validated_credential_path(path: str) -> Path:
    root = Path(os.environ.get("DATA_SOURCE_SECRET_ROOT", "/run/secrets/data-sources")).resolve()
    candidate = Path(path)
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, ValueError) as exc:
        raise AdapterUnavailable("data source credentials unavailable") from exc
    if resolved == root:
        raise AdapterUnavailable("data source credentials unavailable")
    return resolved


def _json_default(value: object) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError("unsupported result value")


def mask_value(value: object, masking: str) -> object:
    if value is None or masking == "NONE":
        return value
    rendered = str(value)
    if masking == "HASH":
        return hashlib.sha256(rendered.encode()).hexdigest()[:16]
    if masking == "PARTIAL":
        if len(rendered) <= 2:
            return "•" * len(rendered)
        return rendered[0] + "•" * min(8, len(rendered) - 2) + rendered[-1]
    raise AdapterResultInvalid("unknown masking policy")


def build_result(rows: Iterable[Mapping[str, object]], plan: QueryPlan) -> QueryResult:
    columns = [projection.name for projection in plan.projections]
    policies = {projection.name: projection.masking for projection in plan.projections}
    safe_rows: list[dict[str, object]] = []
    truncated = False
    for source_row in rows:
        if len(safe_rows) >= plan.limit:
            truncated = True
            break
        safe_row = {
            column: mask_value(source_row.get(column), policies[column]) for column in columns
        }
        candidate = [*safe_rows, safe_row]
        encoded = json.dumps(
            candidate,
            ensure_ascii=False,
            separators=(",", ":"),
            default=_json_default,
        ).encode()
        if len(encoded) > plan.byte_limit:
            truncated = True
            break
        safe_rows.append(safe_row)
    serialized = json.dumps(
        safe_rows,
        ensure_ascii=False,
        separators=(",", ":"),
        default=_json_default,
    ).encode()
    return QueryResult(
        columns=columns,
        rows=safe_rows,
        row_count=len(safe_rows),
        byte_count=len(serialized),
        truncated=truncated,
    )
