from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
RelativePath = Annotated[str, Field(min_length=1, max_length=1200)]


class ManifestIntegrityError(ValueError):
    pass


class ContractCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    family_key: str = Field(min_length=1, max_length=300)
    title: str = Field(min_length=1, max_length=300)
    normalized_number: str = Field(default="", max_length=120)
    counterparty: str = Field(default="", max_length=300)
    our_legal_entities: list[str] = Field(default_factory=list, max_length=20)
    signed_on: date | None = None
    valid_from: date | None = None
    valid_until: date | None = None
    status: Literal["DRAFT", "ACTIVE", "EXPIRED", "TERMINATED", "UNKNOWN"] = "UNKNOWN"
    subject: str = Field(default="", max_length=10_000)
    total_amount: Decimal | None = None
    currency: str = Field(default="", pattern=r"^$|^[A-Z]{3}$")
    key_terms: dict[str, object] = Field(default_factory=dict)
    risks: list[str] = Field(default_factory=list, max_length=100)


class SourceAlias(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_path: RelativePath


class Locator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    locator_type: Literal["PAGE", "SHEET", "SECTION"]
    locator: str = Field(min_length=1, max_length=240)
    ordinal: int = Field(ge=1, le=100_000)
    text_file: RelativePath
    text_sha256: Sha256
    is_restricted: bool = False
    restricted_reason: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def restricted_locator_has_reason(self) -> Locator:
        if self.is_restricted != bool(self.restricted_reason):
            raise ValueError("restricted locator and reason disagree")
        return self


class ManifestDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sha256: Sha256
    source_file: RelativePath
    title: str = Field(min_length=1, max_length=300)
    kind: Literal[
        "CONTRACT",
        "ADDENDUM",
        "SPECIFICATION",
        "APPENDIX",
        "ESTIMATE",
        "PROPOSAL",
        "ACT",
        "OTHER",
    ]
    document_date: date | None = None
    version_label: str = Field(default="", max_length=120)
    extraction_method: Literal["TEXT", "OCR", "SHEET", "NONE"]
    extraction_status: Literal["READY", "NO_EXTRACTABLE_TEXT", "FAILED"]
    extraction_quality: Decimal | None = Field(default=None, ge=0, le=1)
    restricted_reason: str = Field(default="", max_length=120)
    contract: ContractCard
    structured_metadata: dict[str, object] = Field(default_factory=dict)
    aliases: list[SourceAlias] = Field(min_length=1, max_length=10_000)
    locators: list[Locator] = Field(default_factory=list, max_length=100_000)

    @model_validator(mode="after")
    def extraction_state_is_consistent(self) -> ManifestDocument:
        if self.extraction_status == "READY" and not self.locators:
            raise ValueError("ready document requires locators")
        if self.extraction_status != "READY" and self.locators:
            raise ValueError("non-ready document cannot contain locators")
        if len({locator.ordinal for locator in self.locators}) != len(self.locators):
            raise ValueError("locator ordinals must be unique")
        return self


class ContractImportManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["contract-import-v1"]
    generated_at: datetime
    archive_path: RelativePath
    archive_sha256: Sha256
    expected_documents: int = Field(ge=1, le=10_000)
    expected_aliases: int = Field(ge=1, le=100_000)
    documents: list[ManifestDocument] = Field(min_length=1, max_length=10_000)

    @model_validator(mode="after")
    def counts_and_hashes_are_unique(self) -> ContractImportManifest:
        if self.generated_at.tzinfo is None:
            raise ValueError("generated_at must be timezone-aware")
        if self.expected_documents != len(self.documents):
            raise ValueError("document count mismatch")
        if self.expected_aliases != sum(len(document.aliases) for document in self.documents):
            raise ValueError("alias count mismatch")
        if len({document.sha256 for document in self.documents}) != len(self.documents):
            raise ValueError("document hashes must be unique")
        return self


@dataclass(frozen=True, slots=True)
class LoadedManifest:
    manifest: ContractImportManifest
    root: Path
    manifest_sha256: str

    def resolve(self, relative_path: str) -> Path:
        return _resolve_below(self.root, relative_path)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_below(root: Path, relative_path: str) -> Path:
    pure = PurePosixPath(relative_path)
    if pure.is_absolute() or ".." in pure.parts or "" in pure.parts:
        raise ManifestIntegrityError("manifest contains unsafe path")
    candidate = (root / Path(*pure.parts)).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError as exc:
        raise ManifestIntegrityError("manifest path leaves import root") from exc
    if not candidate.is_file():
        raise ManifestIntegrityError("manifest file is missing")
    return candidate


def load_manifest(path: Path) -> LoadedManifest:
    manifest_path = path.resolve()
    try:
        raw = manifest_path.read_bytes()
        manifest = ContractImportManifest.model_validate(json.loads(raw))
        root = manifest_path.parent
        archive = _resolve_below(root, manifest.archive_path)
        if _sha256(archive) != manifest.archive_sha256:
            raise ManifestIntegrityError("archive hash mismatch")
        seen_aliases: set[str] = set()
        for document in manifest.documents:
            original = _resolve_below(root, document.source_file)
            if _sha256(original) != document.sha256:
                raise ManifestIntegrityError("original hash mismatch")
            for alias in document.aliases:
                pure_alias = PurePosixPath(alias.source_path)
                if pure_alias.is_absolute() or ".." in pure_alias.parts:
                    raise ManifestIntegrityError("manifest contains unsafe alias")
                if alias.source_path in seen_aliases:
                    raise ManifestIntegrityError("source aliases must be unique")
                seen_aliases.add(alias.source_path)
            for locator in document.locators:
                text_file = _resolve_below(root, locator.text_file)
                if _sha256(text_file) != locator.text_sha256:
                    raise ManifestIntegrityError("locator hash mismatch")
    except ManifestIntegrityError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ManifestIntegrityError("invalid contract import manifest") from exc
    return LoadedManifest(
        manifest=manifest,
        root=root,
        manifest_sha256=hashlib.sha256(raw).hexdigest(),
    )

