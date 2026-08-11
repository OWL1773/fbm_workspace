from __future__ import annotations

from uuid import UUID

from django.db.models import Prefetch, QuerySet
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.accounts.models import User
from apps.files.models import Attachment
from apps.workspace.services.projects import projects_for

from .models import Contract, ContractChunk, ContractDocument
from .services import ContractSearchQuery, ContractSearchResult, search_contracts


def _actor(request: HttpRequest) -> User:
    if not isinstance(request.user, User) or not request.user.is_active:
        raise Http404
    return request.user


def _visible_documents(actor: User) -> QuerySet[ContractDocument]:
    documents = ContractDocument.objects.select_related(
        "contract", "attachment", "project"
    ).filter(
        project__in=projects_for(actor),
        attachment__status=Attachment.Status.CLEAN,
    )
    if actor.role.code != "OWNER":
        documents = documents.filter(restricted_reason="")
    return documents


def _no_store(response: HttpResponse) -> HttpResponse:
    response["Cache-Control"] = "no-store, max-age=0"
    response["Pragma"] = "no-cache"
    return response


@require_GET
def contract_index(request: HttpRequest) -> HttpResponse:
    actor = _actor(request)
    query_text = request.GET.get("q", "").strip()[:500]
    results: list[ContractSearchResult] = []
    documents: list[ContractDocument] = []
    if query_text:
        results = search_contracts(actor, ContractSearchQuery(query=query_text, limit=5))
    else:
        documents = list(_visible_documents(actor).order_by("-document_date", "title")[:50])
    response = render(
        request,
        "contracts/index.html",
        {"query": query_text, "results": results, "documents": documents},
    )
    return _no_store(response)


@require_GET
def contract_detail(request: HttpRequest, contract_id: UUID) -> HttpResponse:
    actor = _actor(request)
    visible_documents = _visible_documents(actor).filter(contract_id=contract_id)
    if not visible_documents.exists():
        raise Http404
    chunks = ContractChunk.objects.order_by("ordinal")
    if actor.role.code != "OWNER":
        chunks = chunks.filter(is_restricted=False)
    try:
        contract = (
            Contract.objects.filter(project__in=projects_for(actor), pk=contract_id)
            .prefetch_related(
                Prefetch(
                    "documents",
                    queryset=visible_documents.prefetch_related(
                        Prefetch("chunks", queryset=chunks, to_attr="visible_chunks")
                    ),
                    to_attr="visible_documents",
                )
            )
            .get()
        )
    except Contract.DoesNotExist as exc:
        raise Http404 from exc
    response = render(request, "contracts/detail.html", {"contract": contract})
    return _no_store(response)

