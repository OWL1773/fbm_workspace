#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from openpyxl import load_workbook  # type: ignore[import-untyped]

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "services" / "workspace_web"))

from apps.contracts.manifest import load_manifest  # noqa: E402

SUPPORTED_SUFFIXES = frozenset({".pdf", ".docx", ".doc", ".xlsx"})
MAX_FILES = 2_000
MAX_UNCOMPRESSED = 250 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100
MAX_NESTED_DEPTH = 2
RESTRICTED_PATTERN = re.compile(
    r"(?:зарплат|оклад|индивидуальн\w*\s+ставк|персональн\w*\s+ставк)", re.IGNORECASE
)


class PreparationError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class SourceCopy:
    alias: str
    content: bytes
    suffix: str


@dataclass(frozen=True, slots=True)
class ExtractedLocator:
    locator_type: str
    locator: str
    text: str
    restricted_reason: str


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _safe_member_name(name: str) -> str:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or ".." in path.parts or any(ord(char) < 32 for char in normalized):
        raise PreparationError("archive contains unsafe path")
    return str(path)


def _read_archive(
    content: bytes,
    *,
    alias_prefix: str = "",
    depth: int = 0,
) -> list[SourceCopy]:
    if depth > MAX_NESTED_DEPTH:
        raise PreparationError("nested archive depth exceeded")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_FILES:
                raise PreparationError("archive contains too many files")
            total_uncompressed = sum(entry.file_size for entry in entries)
            total_compressed = sum(max(entry.compress_size, 1) for entry in entries)
            if total_uncompressed > MAX_UNCOMPRESSED:
                raise PreparationError("archive expands beyond limit")
            if total_uncompressed / max(total_compressed, 1) > MAX_COMPRESSION_RATIO:
                raise PreparationError("archive compression ratio is unsafe")
            collected: list[SourceCopy] = []
            for entry in entries:
                if entry.is_dir():
                    continue
                if entry.flag_bits & 0x1:
                    raise PreparationError("encrypted archive is unsupported")
                safe_name = _safe_member_name(entry.filename)
                member_content = archive.read(entry)
                alias = f"{alias_prefix}{safe_name}"
                suffix = PurePosixPath(safe_name).suffix.casefold()
                if suffix == ".zip":
                    collected.extend(
                        _read_archive(
                            member_content,
                            alias_prefix=f"{alias}!/",
                            depth=depth + 1,
                        )
                    )
                elif suffix in SUPPORTED_SUFFIXES:
                    collected.append(SourceCopy(alias=alias, content=member_content, suffix=suffix))
            return collected
    except zipfile.BadZipFile as exc:
        raise PreparationError("invalid ZIP archive") from exc


def _normalize_text(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.replace("\x00", "").splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _restricted_reason(text: str) -> str:
    return "PERSONAL_COMPENSATION" if RESTRICTED_PATTERN.search(text) else ""


def _command_path(name: str, fallback: str | None = None) -> str:
    found = shutil.which(name)
    if found:
        return found
    if fallback and Path(fallback).is_file():
        return fallback
    raise PreparationError(f"required local extractor is unavailable: {name}")


def _pdf_locators(path: Path) -> tuple[list[ExtractedLocator], str, float]:
    pdftotext = _command_path("pdftotext", "/opt/homebrew/bin/pdftotext")
    completed = subprocess.run(  # noqa: S603  # executable resolved from trusted PATH
        [pdftotext, "-layout", str(path), "-"],
        check=True,
        capture_output=True,
    )
    pages = [
        _normalize_text(page.decode("utf-8", errors="replace"))
        for page in completed.stdout.split(b"\f")
    ]
    while pages and not pages[-1]:
        pages.pop()
    useful = sum(len(page) for page in pages)
    if pages and useful / len(pages) >= 80:
        return (
            [
                ExtractedLocator("PAGE", str(index), text, _restricted_reason(text))
                for index, text in enumerate(pages, start=1)
                if text
            ],
            "TEXT",
            0.98,
        )
    return _ocr_pdf(path)


def _ocr_pdf(path: Path) -> tuple[list[ExtractedLocator], str, float]:
    pdftoppm = _command_path("pdftoppm", "/opt/homebrew/bin/pdftoppm")
    tesseract = _command_path("tesseract", "/opt/homebrew/bin/tesseract")
    with tempfile.TemporaryDirectory(prefix="fbm-contract-ocr-") as temp:
        prefix = Path(temp) / "page"
        subprocess.run(  # noqa: S603  # executable resolved from trusted PATH
            [pdftoppm, "-png", "-r", "240", str(path), str(prefix)],
            check=True,
            capture_output=True,
        )
        locators: list[ExtractedLocator] = []
        for index, image in enumerate(sorted(Path(temp).glob("page-*.png")), start=1):
            completed = subprocess.run(  # noqa: S603  # trusted local OCR executable
                [tesseract, str(image), "stdout", "-l", "rus+eng"],
                check=True,
                capture_output=True,
            )
            text = _normalize_text(completed.stdout.decode("utf-8", errors="replace"))
            if text:
                locators.append(
                    ExtractedLocator("PAGE", str(index), text, _restricted_reason(text))
                )
    return locators, "OCR", 0.80


def _office_locators(path: Path) -> tuple[list[ExtractedLocator], str, float]:
    fallback = (
        PROJECT_ROOT
        / ".cache"
        / "codex-runtimes"
        / "codex-primary-runtime"
        / "dependencies"
        / "bin"
        / "override"
        / "soffice"
    )
    system_fallback = (
        "/Users/codima/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/override/soffice"
    )
    soffice = _command_path("soffice", str(fallback) if fallback.is_file() else system_fallback)
    with tempfile.TemporaryDirectory(prefix="fbm-contract-office-") as temp:
        subprocess.run(  # noqa: S603  # trusted local office executable
            [soffice, "--headless", "--convert-to", "pdf", "--outdir", temp, str(path)],
            check=True,
            capture_output=True,
        )
        converted = Path(temp) / f"{path.stem}.pdf"
        if not converted.is_file():
            raise PreparationError("office conversion did not produce PDF")
        return _pdf_locators(converted)


def _sheet_locators(path: Path) -> tuple[list[ExtractedLocator], str, float]:
    workbook = load_workbook(path, read_only=True, data_only=False)
    locators: list[ExtractedLocator] = []
    ordinal = 0
    try:
        for sheet in workbook.worksheets:
            batch: list[str] = []
            start_row = 1
            last_row = 1
            for row_number, row in enumerate(sheet.iter_rows(), start=1):
                rendered = [
                    f"{cell.coordinate}={cell.value}"
                    for cell in row
                    if cell.value is not None and str(cell.value).strip()
                ]
                if rendered:
                    if not batch:
                        start_row = row_number
                    batch.append(" | ".join(rendered))
                    last_row = row_number
                if len(batch) == 200:
                    ordinal += 1
                    text = _normalize_text("\n".join(batch))
                    locators.append(
                        ExtractedLocator(
                            "SHEET",
                            f"{sheet.title}!{start_row}:{last_row}",
                            text,
                            _restricted_reason(text),
                        )
                    )
                    batch = []
            if batch:
                ordinal += 1
                text = _normalize_text("\n".join(batch))
                locators.append(
                    ExtractedLocator(
                        "SHEET",
                        f"{sheet.title}!{start_row}:{last_row}",
                        text,
                        _restricted_reason(text),
                    )
                )
    finally:
        workbook.close()
    return locators, "SHEET", 0.95


def _extract(path: Path, suffix: str) -> tuple[list[ExtractedLocator], str, float]:
    if suffix == ".pdf":
        return _pdf_locators(path)
    if suffix in {".doc", ".docx"}:
        return _office_locators(path)
    if suffix == ".xlsx":
        return _sheet_locators(path)
    raise PreparationError("unsupported contract document")


def _kind(alias: str) -> str:
    name = PurePosixPath(alias.split("!/")[-1]).stem.casefold()
    if "доп" in name or re.search(r"(?:^|[_\s-])дс(?:[_\s-]|$)", name):
        return "ADDENDUM"
    if "тз" in name or "техническ" in name:
        return "SPECIFICATION"
    if "прилож" in name:
        return "APPENDIX"
    if "смет" in name:
        return "ESTIMATE"
    if re.search(r"(?:^|[_\s-])кп(?:[_\s-]|$)", name) or "коммерческ" in name:
        return "PROPOSAL"
    if "акт" in name:
        return "ACT"
    if "договор" in name or "contract" in name:
        return "CONTRACT"
    return "OTHER"


def _family_key(alias: str) -> str:
    outer = alias.split("!/")[0]
    parts = PurePosixPath(outer).parts
    if parts and re.fullmatch(r"20\d{2}(?:-20\d{2})?", parts[0]):
        parts = parts[1:]
    return parts[0][:300] if len(parts) > 1 else PurePosixPath(outer).stem[:300]


def _document_date(text: str) -> str | None:
    match = re.search(r"\b([0-3]?\d)[./]([01]?\d)[./](20\d{2})\b", text[:20_000])
    if not match:
        return None
    day, month, year = (int(part) for part in match.groups())
    try:
        return datetime(year, month, day, tzinfo=UTC).date().isoformat()
    except ValueError:
        return None


def _contract_card(alias: str, title: str, text: str) -> dict[str, object]:
    family = _family_key(alias)
    number_match = re.search(
        r"(?:договор|контракт)\s*(?:№|N)?\s*([A-Za-zА-Яа-я0-9][A-Za-zА-Яа-я0-9_./:-]{2,80})",
        text[:30_000],
        flags=re.IGNORECASE,
    )
    normalized_number = number_match.group(1).strip(".,") if number_match else family
    date_value = _document_date(text)
    return {
        "family_key": family,
        "title": title,
        "normalized_number": normalized_number[:120],
        "counterparty": "",
        "our_legal_entities": [],
        "signed_on": date_value,
        "valid_from": date_value,
        "valid_until": None,
        "status": "UNKNOWN",
        "subject": "",
        "total_amount": None,
        "currency": "",
        "key_terms": {},
        "risks": [],
    }


def prepare(source_archive: Path, output: Path) -> Path:
    archive_content = source_archive.resolve().read_bytes()
    copies = _read_archive(archive_content)
    if not copies:
        raise PreparationError("archive contains no supported documents")
    if output.exists() and any(output.iterdir()):
        raise PreparationError("output directory must be empty")
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    objects = output / "objects"
    text_root = output / "text"
    objects.mkdir(mode=0o700)
    text_root.mkdir(mode=0o700)
    archive_target = output / "archive.zip"
    archive_target.write_bytes(archive_content)
    archive_target.chmod(0o600)

    grouped: dict[str, list[SourceCopy]] = {}
    for copy in copies:
        grouped.setdefault(_sha256_bytes(copy.content), []).append(copy)

    documents: list[dict[str, object]] = []
    for sha256, aliases in sorted(grouped.items()):
        representative = aliases[0]
        source_relative = f"objects/{sha256}{representative.suffix}"
        source_path = output / source_relative
        source_path.write_bytes(representative.content)
        source_path.chmod(0o600)
        locators, method, quality = _extract(source_path, representative.suffix)
        locator_rows: list[dict[str, object]] = []
        document_text: list[str] = []
        for ordinal, locator in enumerate(locators, start=1):
            document_text.append(locator.text)
            relative = f"text/{sha256}/{ordinal:05d}.txt"
            text_path = output / relative
            text_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            text_path.write_text(locator.text, encoding="utf-8")
            text_path.chmod(0o600)
            locator_rows.append(
                {
                    "locator_type": locator.locator_type,
                    "locator": locator.locator,
                    "ordinal": ordinal,
                    "text_file": relative,
                    "text_sha256": _sha256_bytes(locator.text.encode("utf-8")),
                    "is_restricted": bool(locator.restricted_reason),
                    "restricted_reason": locator.restricted_reason,
                }
            )
        primary_alias = representative.alias
        title = PurePosixPath(primary_alias.split("!/")[-1]).stem[:300]
        combined_text = "\n".join(document_text)
        documents.append(
            {
                "sha256": sha256,
                "source_file": source_relative,
                "title": title,
                "kind": _kind(primary_alias),
                "document_date": _document_date(combined_text),
                "version_label": "",
                "extraction_method": method if locators else "NONE",
                "extraction_status": "READY" if locators else "NO_EXTRACTABLE_TEXT",
                "extraction_quality": f"{quality:.3f}" if locators else None,
                "restricted_reason": "",
                "contract": _contract_card(primary_alias, title, combined_text),
                "structured_metadata": {},
                "aliases": [{"source_path": copy.alias} for copy in aliases],
                "locators": locator_rows,
            }
        )

    manifest = {
        "schema_version": "contract-import-v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "archive_path": "archive.zip",
        "archive_sha256": _sha256_bytes(archive_content),
        "expected_documents": len(documents),
        "expected_aliases": len(copies),
        "documents": documents,
    }
    manifest_path = output / "contract-import-v1.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    manifest_path.chmod(0o600)
    load_manifest(manifest_path)
    return manifest_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare a private FBM contract import bundle")
    parser.add_argument("source_archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        manifest = prepare(args.source_archive, args.output)
    except (OSError, PreparationError, subprocess.SubprocessError, ValueError) as exc:
        print(f"contract import preparation failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    loaded = load_manifest(manifest)
    print(
        json.dumps(
            {
                "documents": loaded.manifest.expected_documents,
                "aliases": loaded.manifest.expected_aliases,
                "archive_sha256": loaded.manifest.archive_sha256,
                "manifest_sha256": loaded.manifest_sha256,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
