"""Spreadsheet-safe export rendering primitives."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal

DANGEROUS_SPREADSHEET_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def export_cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return str(value)


def sanitize_spreadsheet_cell(value: object) -> str:
    rendered = export_cell_text(value)
    if rendered.startswith(DANGEROUS_SPREADSHEET_PREFIXES):
        return "'" + rendered
    return rendered


def csv_bytes(*, columns: list[str], rows: Iterable[Mapping[str, object]]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, dialect="excel", lineterminator="\r\n")
    writer.writerow(sanitize_spreadsheet_cell(column) for column in columns)
    for row in rows:
        writer.writerow(sanitize_spreadsheet_cell(row.get(column)) for column in columns)
    return stream.getvalue().encode("utf-8-sig")
