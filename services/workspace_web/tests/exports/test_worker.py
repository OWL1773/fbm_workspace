from __future__ import annotations

import hashlib

import pytest
from apps.catalog.query_schema import SemanticQuery
from apps.exports.artifacts import render_artifact
from apps.exports.models import ExportRequest
from apps.exports.policy import ExportCommand
from apps.exports.services import create_export_request
from apps.exports.tasks import build_export_artifact
from openpyxl import load_workbook

pytestmark = pytest.mark.django_db


class MemoryExportStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, content: bytes, content_type: str) -> None:
        del content_type
        self.objects[key] = content

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)


def _small_request(export_catalog, monkeypatch) -> ExportRequest:
    dataset = export_catalog["dataset"]
    monkeypatch.setattr("apps.exports.services.transaction.on_commit", lambda callback: None)
    return create_export_request(
        export_catalog["member"],
        ExportCommand(
            dataset_id=dataset.id,
            query=SemanticQuery(
                dataset_id=dataset.id,
                metrics=["row_count"],
                dimensions=["name"],
                limit=100,
            ),
            format="CSV",
            reason="Synthetic worker test",
        ),
    )


def test_worker_builds_private_artifact_manifest_and_checksum(export_catalog, monkeypatch) -> None:
    request = _small_request(export_catalog, monkeypatch)
    store = MemoryExportStore()

    artifact = build_export_artifact(request.id, store=store)

    request.refresh_from_db()
    assert request.status == ExportRequest.Status.READY
    assert artifact.object_key in store.objects
    assert artifact.manifest_object_key in store.objects
    assert b"'=FORMULA-CANARY" in store.objects[artifact.object_key]
    assert artifact.sha256 == hashlib.sha256(store.objects[artifact.object_key]).hexdigest()
    assert artifact.manifest["row_count"] == 2
    assert "salary" not in str(artifact.manifest).casefold()


def test_xlsx_and_zip_renderers_neutralize_formula_cells() -> None:
    import io
    import zipfile

    from apps.catalog.query_schema import QueryResult

    result = QueryResult(
        columns=["name"],
        rows=[{"name": "=FORMULA-CANARY"}],
        row_count=1,
        byte_count=20,
    )
    manifest = {"row_count": 1, "query_hash": "0" * 64}

    xlsx = render_artifact("XLSX", result, manifest)
    workbook = load_workbook(io.BytesIO(xlsx.content), read_only=True, data_only=False)
    assert workbook["Данные"]["A2"].value == "'=FORMULA-CANARY"
    assert "Сведения о выгрузке" in workbook.sheetnames

    zipped = render_artifact("ZIP", result, manifest)
    with zipfile.ZipFile(io.BytesIO(zipped.content)) as archive:
        assert b"'=FORMULA-CANARY" in archive.read("data.csv")
        assert "row_count" in archive.read("manifest.json").decode()
