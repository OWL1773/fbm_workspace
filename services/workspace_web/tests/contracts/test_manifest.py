from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from apps.contracts.manifest import ManifestIntegrityError, load_manifest
from openpyxl import Workbook


def _preparer_module():
    script = Path(__file__).resolve().parents[4] / "scripts" / "prepare-contract-import.py"
    spec = importlib.util.spec_from_file_location("fbm_prepare_contract_import", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_preparer_repairs_utf8_names_stored_without_zip_flag() -> None:
    preparer = _preparer_module()

    assert preparer._decode_zip_name("╨Ü╨ƒ 24-26", 0) == "КП 24-26"
    assert preparer._decode_zip_name("КП 24-26", 0x800) == "КП 24-26"


def test_preparer_builds_detailed_contract_card_and_sections() -> None:
    preparer = _preparer_module()
    text = """
    Договор возмездного оказания услуг № SYN/2026-1
    г. Москва 26 августа 2026 года
    Общество с ограниченной ответственностью «Синтетический заказчик», Заказчик,
    и Общество с ограниченной ответственностью «ФБМ АНАЛИТИКС», Исполнитель.
    1. ПРЕДМЕТ ДОГОВОРА
    1.1. Исполнитель оказывает услуги технической поддержки платформы.
    1.2. Результат передаётся Заказчику.
    3. СТОИМОСТЬ И ПОРЯДОК РАСЧЕТОВ
    3.1. Общая стоимость услуг составляет 1 200 000,00 рублей без НДС.
    3.2. Оплата производится ежемесячно после подписания акта.
    5. ОТВЕТСТВЕННОСТЬ СТОРОН
    5.1. За просрочку уплачивается неустойка.
    8. СРОК ДЕЙСТВИЯ И РАСТОРЖЕНИЕ
    8.1. Договор действует с 26.08.2026 г. по 25.08.2027 г.
    """

    card = preparer._contract_card(
        "2024-2026/SYN/Договор SYN.docx", "Договор SYN", text
    )
    metadata = preparer._structured_metadata(text)

    assert card["normalized_number"] == "SYN/2026-1"
    assert card["counterparty"] == "Синтетический заказчик"
    assert card["our_legal_entities"] == ["ФБМ АНАЛИТИКС"]
    assert card["signed_on"] == "2026-08-26"
    assert card["valid_until"] == "2027-08-25"
    assert card["total_amount"] == "1200000.00"
    assert "технической поддержки" in card["subject"]
    assert "payment_terms" in metadata
    assert "liability" in metadata
    assert "Неустойка" in card["risks"][0]


def test_preparer_splits_generic_proposals_and_explicit_contract_codes() -> None:
    preparer = _preparer_module()

    assert (
        preparer._family_key("2024-2026/КП 24-26/КП_ФБМ_АЛЬФА БАНК.pdf")
        == "КП_ФБМ_АЛЬФА БАНК"
    )
    assert (
        preparer._family_key("2024-2026/REGPUR-8430/2026/Договор ВК-1.1-26-069.docx")
        == "ВК-1.1-26-069"
    )
    assert (
        preparer._family_key("2024-2026/КП 24-26/L.zip!/КП BAPI 2.0.pdf")
        == "КП BAPI 2.0"
    )
    assert preparer._family_key("2024-2026/№ВК_1_1_26_3175/смета.xlsx") == "ВК-1.1-26-3175"


def test_preparer_consolidates_the_most_detailed_card_for_each_family() -> None:
    preparer = _preparer_module()
    documents = [
        {
            "contract": {
                "family_key": "SYN-1",
                "title": "Договор SYN-1",
                "normalized_number": "SYN-1",
                "counterparty": "",
                "our_legal_entities": [],
                "signed_on": None,
                "valid_from": None,
                "valid_until": None,
                "status": "UNKNOWN",
                "subject": "",
                "total_amount": None,
                "currency": "",
                "key_terms": {"payment_terms": "После акта"},
                "risks": [],
            }
        },
        {
            "contract": {
                "family_key": "SYN-1",
                "title": "Договор SYN-1",
                "normalized_number": "SYN-1",
                "counterparty": "ООО Контрагент",
                "our_legal_entities": ["ФБМ АНАЛИТИКС"],
                "signed_on": "2026-08-01",
                "valid_from": "2026-08-01",
                "valid_until": "2027-07-31",
                "status": "ACTIVE",
                "subject": "Подробный предмет",
                "total_amount": "1000.00",
                "currency": "RUB",
                "key_terms": {"termination": "Уведомление за 30 дней"},
                "risks": ["Риск"],
            }
        },
    ]

    preparer._consolidate_contract_cards(documents)

    assert documents[0]["contract"] == documents[1]["contract"]
    assert documents[0]["contract"]["counterparty"] == "ООО Контрагент"
    assert documents[0]["contract"]["key_terms"] == {
        "payment_terms": "После акта",
        "termination": "Уведомление за 30 дней",
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_manifest_bundle(root: Path) -> Path:
    (root / "objects").mkdir(parents=True)
    (root / "text").mkdir()
    archive = root / "archive.zip"
    archive.write_bytes(b"synthetic archive")
    source = root / "objects" / "document.pdf"
    source.write_bytes(b"%PDF-synthetic")
    text = root / "text" / "page-1.txt"
    text.write_text("Синтетические условия оплаты", encoding="utf-8")
    manifest = {
        "schema_version": "contract-import-v1",
        "generated_at": "2026-08-11T10:00:00Z",
        "archive_path": "archive.zip",
        "archive_sha256": _sha256(archive),
        "expected_documents": 1,
        "expected_aliases": 1,
        "documents": [
            {
                "sha256": _sha256(source),
                "source_file": "objects/document.pdf",
                "title": "Синтетический договор",
                "kind": "CONTRACT",
                "document_date": "2026-08-10",
                "version_label": "",
                "extraction_method": "TEXT",
                "extraction_status": "READY",
                "extraction_quality": "0.990",
                "restricted_reason": "",
                "contract": {
                    "family_key": "SYNTHETIC-1",
                    "title": "Синтетический договор",
                    "normalized_number": "SYNTHETIC-1",
                    "counterparty": "ООО Тест",
                    "our_legal_entities": ["ООО ФБМ"],
                    "signed_on": "2026-08-10",
                    "valid_from": "2026-08-10",
                    "valid_until": "2026-12-31",
                    "status": "ACTIVE",
                    "subject": "Тестовые услуги",
                    "total_amount": "1000.00",
                    "currency": "RUB",
                    "key_terms": {"payment_terms": "После приёмки"},
                    "risks": [],
                },
                "structured_metadata": {"payment_terms": "После приёмки"},
                "aliases": [{"source_path": "Договоры/SYNTHETIC-1/договор.pdf"}],
                "locators": [
                    {
                        "locator_type": "PAGE",
                        "locator": "1",
                        "ordinal": 1,
                        "text_file": "text/page-1.txt",
                        "text_sha256": _sha256(text),
                        "is_restricted": False,
                        "restricted_reason": "",
                    }
                ],
            }
        ],
    }
    path = root / "contract-import-v1.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return path


def test_manifest_verifies_archive_original_and_locator_hashes(tmp_path: Path) -> None:
    manifest_path = _write_manifest_bundle(tmp_path)

    loaded = load_manifest(manifest_path)

    assert loaded.manifest.expected_documents == 1
    assert loaded.manifest.expected_aliases == 1
    assert loaded.resolve("objects/document.pdf").is_file()
    assert len(loaded.manifest_sha256) == 64

    (tmp_path / "text" / "page-1.txt").write_text("изменено", encoding="utf-8")
    with pytest.raises(ManifestIntegrityError, match="locator hash"):
        load_manifest(manifest_path)


def test_manifest_rejects_traversal_and_unknown_fields(tmp_path: Path) -> None:
    path = _write_manifest_bundle(tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["documents"][0]["source_file"] = "../outside.pdf"
    payload["documents"][0]["unexpected"] = "not allowed"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ManifestIntegrityError):
        load_manifest(path)


def _xlsx_bytes(path: Path) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Смета"
    sheet["A1"] = "Услуга"
    sheet["B1"] = "Стоимость"
    sheet["A2"] = "Поддержка"
    sheet["B2"] = "=500+500"
    workbook.save(path)
    return path.read_bytes()


def test_preparer_deduplicates_nested_archive_and_preserves_sheet_locators(
    tmp_path: Path,
) -> None:
    workbook_path = tmp_path / "source.xlsx"
    workbook = _xlsx_bytes(workbook_path)
    nested_path = tmp_path / "nested.zip"
    with zipfile.ZipFile(nested_path, "w") as nested:
        nested.writestr("копия.xlsx", workbook)
    source_archive = tmp_path / "contracts.zip"
    with zipfile.ZipFile(source_archive, "w") as archive:
        archive.writestr("2024-2026/TEST/смета.xlsx", workbook)
        archive.writestr("2024-2026/TEST/дубликат.xlsx", workbook)
        archive.writestr("2024-2026/TEST/вложение.zip", nested_path.read_bytes())
        archive.writestr("__MACOSX/2024-2026/TEST/._смета.xlsx", b"AppleDouble")
    output = tmp_path / "prepared"
    script = Path(__file__).resolve().parents[4] / "scripts" / "prepare-contract-import.py"

    completed = subprocess.run(  # noqa: S603
        [sys.executable, str(script), str(source_archive), str(output)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
    loaded = load_manifest(output / "contract-import-v1.json")
    assert loaded.manifest.expected_documents == 1
    assert loaded.manifest.expected_aliases == 3
    document = loaded.manifest.documents[0]
    assert document.extraction_method == "SHEET"
    assert len(document.aliases) == 3
    assert document.locators[0].locator_type == "SHEET"
    assert document.locators[0].locator.startswith("Смета!")


def test_preparer_rejects_unsafe_archive_paths(tmp_path: Path) -> None:
    source_archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(source_archive, "w") as archive:
        archive.writestr("../escape.xlsx", b"unsafe")
    output = tmp_path / "prepared"
    script = Path(__file__).resolve().parents[4] / "scripts" / "prepare-contract-import.py"

    completed = subprocess.run(  # noqa: S603
        [sys.executable, str(script), str(source_archive), str(output)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode != 0
    assert not (tmp_path / "escape.xlsx").exists()
