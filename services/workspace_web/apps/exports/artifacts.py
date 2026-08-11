from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass

from fbm_common.export_safety import csv_bytes, export_cell_text, sanitize_spreadsheet_cell
from openpyxl import Workbook  # type: ignore[import-untyped]

from apps.catalog.query_schema import QueryResult


@dataclass(frozen=True, slots=True)
class RenderedArtifact:
    content: bytes
    extension: str
    content_type: str
    manifest_content: bytes


def _json_default(value: object) -> str:
    return export_cell_text(value)


def _manifest_bytes(manifest: dict[str, object]) -> bytes:
    return json.dumps(
        manifest,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
        default=_json_default,
    ).encode("utf-8")


def _xlsx_bytes(result: QueryResult, manifest: dict[str, object]) -> bytes:
    workbook = Workbook()
    data = workbook.active
    data.title = "Данные"
    data.append([sanitize_spreadsheet_cell(column) for column in result.columns])
    for row in result.rows:
        data.append([sanitize_spreadsheet_cell(row.get(column)) for column in result.columns])
    details = workbook.create_sheet("Сведения о выгрузке")
    details.append(["Параметр", "Значение"])
    for key, value in sorted(manifest.items()):
        details.append([sanitize_spreadsheet_cell(key), sanitize_spreadsheet_cell(value)])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def render_artifact(
    file_format: str,
    result: QueryResult,
    manifest: dict[str, object],
) -> RenderedArtifact:
    manifest_content = _manifest_bytes(manifest)
    if file_format == "CSV":
        content = csv_bytes(columns=result.columns, rows=result.rows)
        return RenderedArtifact(content, "csv", "text/csv; charset=utf-8", manifest_content)
    if file_format == "JSONL":
        content = b"".join(
            json.dumps(
                row,
                ensure_ascii=False,
                separators=(",", ":"),
                default=_json_default,
            ).encode("utf-8")
            + b"\n"
            for row in result.rows
        )
        return RenderedArtifact(
            content,
            "jsonl",
            "application/x-ndjson",
            manifest_content,
        )
    if file_format == "XLSX":
        return RenderedArtifact(
            _xlsx_bytes(result, manifest),
            "xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            manifest_content,
        )
    if file_format == "ZIP":
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("data.csv", csv_bytes(columns=result.columns, rows=result.rows))
            archive.writestr("manifest.json", manifest_content)
        return RenderedArtifact(output.getvalue(), "zip", "application/zip", manifest_content)
    raise ValueError("unsupported export format")
