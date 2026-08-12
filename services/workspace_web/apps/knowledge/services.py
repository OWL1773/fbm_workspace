from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
from django.db import connection
from django.db.models import QuerySet

from apps.accounts.models import User
from apps.files.models import Attachment
from apps.workspace.services.projects import projects_for

from .models import KnowledgeChunk


@dataclass(frozen=True, slots=True)
class KnowledgeSearchQuery:
    query: str
    project_id: UUID | None = None
    limit: int = 5

    def __post_init__(self) -> None:
        normalized = self.query.strip()
        if not normalized or len(normalized) > 500 or not 1 <= self.limit <= 5:
            raise ValueError("knowledge search is outside allowed bounds")


@dataclass(frozen=True, slots=True)
class KnowledgeSearchResult:
    document_id: UUID
    title: str
    version: str
    effective_date: date
    source_name: str
    heading_path: str
    start_line: int
    end_line: int
    text: str


def _base_chunks(actor: User, query: KnowledgeSearchQuery) -> QuerySet[KnowledgeChunk]:
    chunks = KnowledgeChunk.objects.select_related(
        "document",
        "document__attachment",
        "document__project",
    ).filter(
        document__project__in=projects_for(actor),
        document__is_current=True,
        document__mcp_visible=True,
        document__restricted_reason="",
        document__attachment__status=Attachment.Status.CLEAN,
        is_restricted=False,
        restricted_reason="",
    )
    if query.project_id is not None:
        chunks = chunks.filter(document__project_id=query.project_id)
    return chunks


def _matching_chunks(actor: User, query: KnowledgeSearchQuery) -> list[KnowledgeChunk]:
    chunks = _base_chunks(actor, query)
    normalized = query.query.strip()
    if connection.vendor == "postgresql":
        vector = (
            SearchVector("text", weight="A", config="russian")
            + SearchVector("heading_path", weight="A", config="simple")
            + SearchVector("document__title", weight="B", config="russian")
            + SearchVector("document__document_key", weight="B", config="simple")
        )
        search_query = SearchQuery(normalized, search_type="websearch", config="russian") | (
            SearchQuery(normalized, search_type="websearch", config="simple")
        )
        return list(
            chunks.annotate(search_rank=SearchRank(vector, search_query))
            .filter(search_rank__gt=0)
            .order_by("-search_rank", "document_id", "ordinal")[: query.limit]
        )

    terms = [
        term if len(term) <= 4 else term[: max(4, len(term) - 3)]
        for term in re.findall(r"[\w-]+", normalized.casefold(), flags=re.UNICODE)
    ]
    matches: list[KnowledgeChunk] = []
    for chunk in chunks.order_by("document_id", "ordinal")[:2_000]:
        haystack = "\n".join(
            (
                chunk.text,
                chunk.heading_path,
                chunk.document.title,
                chunk.document.document_key,
            )
        ).casefold()
        if all(term in haystack for term in terms):
            matches.append(chunk)
            if len(matches) == query.limit:
                break
    return matches


def search_knowledge(
    actor: User,
    query: KnowledgeSearchQuery,
) -> list[KnowledgeSearchResult]:
    return [
        KnowledgeSearchResult(
            document_id=chunk.document_id,
            title=chunk.document.title,
            version=chunk.document.version,
            effective_date=chunk.document.effective_date,
            source_name=chunk.document.attachment.original_name,
            heading_path=chunk.heading_path,
            start_line=chunk.start_line,
            end_line=chunk.end_line,
            text=chunk.text[:1_200],
        )
        for chunk in _matching_chunks(actor, query)
    ]
