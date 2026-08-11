from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
from django.db import connection
from django.db.models import QuerySet

from apps.accounts.models import User
from apps.files.models import Attachment
from apps.workspace.services.projects import projects_for

from .models import ContractChunk, ContractDocument

MCP_METADATA_KEYS = frozenset(
    {
        "acceptance",
        "confidentiality",
        "intellectual_property",
        "liability",
        "obligations",
        "payment_terms",
        "tax_terms",
        "termination",
    }
)


@dataclass(frozen=True, slots=True)
class ContractSearchQuery:
    query: str
    year: int | None = None
    document_kind: str | None = None
    contract_id: UUID | None = None
    limit: int = 5

    def __post_init__(self) -> None:
        normalized = self.query.strip()
        if len(normalized) > 500 or not 1 <= self.limit <= 5:
            raise ValueError("contract search is outside allowed bounds")
        if not normalized and self.document_kind is None and self.contract_id is None:
            raise ValueError("contract search requires a query or filter")
        if (
            self.document_kind is not None
            and self.document_kind not in ContractDocument.Kind.values
        ):
            raise ValueError("unknown contract document kind")
        if self.year is not None and not 1900 <= self.year <= 2200:
            raise ValueError("contract year is outside allowed bounds")


@dataclass(frozen=True, slots=True)
class ContractSnippet:
    source_name: str
    locator_type: str
    locator: str
    text: str


@dataclass(frozen=True, slots=True)
class ContractSearchResult:
    document_id: UUID
    contract_id: UUID
    title: str
    document_kind: str
    document_date: date | None
    contract_number: str
    counterparty: str
    subject: str
    status: str
    total_amount: str | None
    currency: str
    valid_from: date | None
    valid_until: date | None
    key_terms: dict[str, object]
    risks: tuple[str, ...]
    metadata: dict[str, object]
    snippets: tuple[ContractSnippet, ...]


def _safe_mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        return {}
    return {str(key): child for key, child in value.items() if str(key) in MCP_METADATA_KEYS}


def _safe_risks(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(str(item)[:500] for item in value[:20])


def _base_chunks(actor: User, query: ContractSearchQuery) -> QuerySet[ContractChunk]:
    chunks = ContractChunk.objects.select_related(
        "document",
        "document__attachment",
        "document__contract",
        "document__project",
    ).filter(
        document__project__in=projects_for(actor),
        document__mcp_visible=True,
        document__restricted_reason="",
        document__attachment__status=Attachment.Status.CLEAN,
        is_restricted=False,
    )
    if query.year is not None:
        chunks = chunks.filter(document__document_date__year=query.year)
    if query.document_kind is not None:
        chunks = chunks.filter(document__kind=query.document_kind)
    if query.contract_id is not None:
        chunks = chunks.filter(document__contract_id=query.contract_id)
    return chunks


def _matching_chunks(actor: User, query: ContractSearchQuery) -> list[ContractChunk]:
    chunks = _base_chunks(actor, query)
    normalized = query.query.strip()
    if not normalized:
        return list(chunks.order_by("document_id", "ordinal")[: query.limit * 12])
    if connection.vendor == "postgresql":
        vector = (
            SearchVector("text", weight="A", config="russian")
            + SearchVector("document__title", weight="B", config="russian")
            + SearchVector("document__contract__title", weight="B", config="russian")
            + SearchVector("document__contract__normalized_number", weight="A", config="simple")
            + SearchVector("document__contract__counterparty", weight="B", config="russian")
            + SearchVector("document__contract__subject", weight="B", config="russian")
        )
        search_query = SearchQuery(normalized, search_type="websearch", config="russian")
        return list(
            chunks.annotate(search_rank=SearchRank(vector, search_query))
            .filter(search_rank__gt=0)
            .order_by("-search_rank", "document_id", "ordinal")[: query.limit * 12]
        )
    terms = [
        term[: max(4, len(term) - 3)]
        for term in re.findall(r"[\w-]+", normalized.casefold(), flags=re.UNICODE)
    ]
    matches: list[ContractChunk] = []
    for chunk in chunks.order_by("document_id", "ordinal")[:2_000]:
        document = chunk.document
        contract = document.contract
        haystack = "\n".join(
            (
                chunk.text,
                document.title,
                contract.title,
                contract.normalized_number,
                contract.counterparty,
                contract.subject,
            )
        ).casefold()
        if all(term in haystack for term in terms):
            matches.append(chunk)
            if len(matches) == query.limit * 12:
                break
    return matches


def _decimal_string(value: Decimal | None) -> str | None:
    return format(value, "f") if value is not None else None


def search_contracts(actor: User, query: ContractSearchQuery) -> list[ContractSearchResult]:
    chunks = _matching_chunks(actor, query)
    grouped: dict[UUID, list[ContractChunk]] = {}
    for chunk in chunks:
        grouped.setdefault(chunk.document_id, []).append(chunk)
    results: list[ContractSearchResult] = []
    for document_chunks in grouped.values():
        first = document_chunks[0]
        document = first.document
        contract = document.contract
        snippets = tuple(
            ContractSnippet(
                source_name=document.attachment.original_name,
                locator_type=chunk.locator_type,
                locator=chunk.locator,
                text=chunk.text[:600],
            )
            for chunk in document_chunks[:3]
        )
        results.append(
            ContractSearchResult(
                document_id=document.id,
                contract_id=contract.id,
                title=document.title,
                document_kind=document.kind,
                document_date=document.document_date,
                contract_number=contract.normalized_number,
                counterparty=contract.counterparty,
                subject=contract.subject,
                status=contract.status,
                total_amount=_decimal_string(contract.total_amount),
                currency=contract.currency,
                valid_from=contract.valid_from,
                valid_until=contract.valid_until,
                key_terms=_safe_mapping(contract.key_terms),
                risks=_safe_risks(contract.risks),
                metadata=_safe_mapping(document.structured_metadata),
                snippets=snippets,
            )
        )
        if len(results) == query.limit:
            break
    return results
