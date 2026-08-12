from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest

pytestmark = pytest.mark.django_db


def _search_api():
    try:
        from apps.knowledge.services import KnowledgeSearchQuery, search_knowledge
    except ModuleNotFoundError:
        pytest.fail("knowledge search is not implemented")
    return KnowledgeSearchQuery, search_knowledge


def _fixture(roles):
    from apps.accounts.models import ProjectPermission, User
    from apps.files.models import Attachment
    from apps.knowledge.models import KnowledgeChunk, KnowledgeDocument
    from apps.workspace.models import Client, Project, ProjectMember

    member = User.objects.create_user(email="reader@example.test", role=roles["member"])
    outsider = User.objects.create_user(email="outsider@example.test", role=roles["member"])
    project = Project.objects.create(
        client=Client.objects.create(name="Knowledge", slug=f"knowledge-{uuid4().hex[:8]}"),
        name="Analytics",
        code=f"K-{uuid4().hex[:6]}",
        created_by=member,
    )
    ProjectMember.objects.create(project=project, user=member)
    ProjectPermission.objects.create(
        project_id=project.id,
        user=member,
        permission=roles["permissions"]["project.view"],
    )

    old_attachment = Attachment.objects.create(
        project=project,
        uploaded_by=member,
        original_name="policy-old.md",
        object_key=f"clean/{uuid4()}",
        declared_mime="text/plain",
        detected_mime="text/plain",
        size_bytes=100,
        sha256="1" * 64,
        status=Attachment.Status.CLEAN,
    )
    old_document = KnowledgeDocument.objects.create(
        project=project,
        attachment=old_attachment,
        document_key="language-gate",
        title="Language gate",
        version="0.9",
        effective_date=date(2026, 6, 1),
        source_sha256="1" * 64,
        is_current=False,
    )
    KnowledgeChunk.objects.create(
        document=old_document,
        ordinal=1,
        heading_path="Old rule",
        start_line=1,
        end_line=2,
        text="Старое правило автоматически ставило rejected.",
        text_sha256="2" * 64,
    )

    attachment = Attachment.objects.create(
        project=project,
        uploaded_by=member,
        original_name="ru_language_gate_rules.md",
        object_key=f"clean/{uuid4()}",
        declared_mime="text/plain",
        detected_mime="text/plain",
        size_bytes=500,
        sha256="3" * 64,
        status=Attachment.Status.CLEAN,
    )
    document = KnowledgeDocument.objects.create(
        project=project,
        attachment=attachment,
        document_key="language-gate",
        title="Правила language gate",
        version="1.0",
        effective_date=date(2026, 7, 1),
        source_sha256="3" * 64,
        is_current=True,
    )
    public = KnowledgeChunk.objects.create(
        document=document,
        ordinal=1,
        heading_path="Правила / Жёсткие инварианты / UTF-8",
        start_line=73,
        end_line=81,
        text=(
            "Автомат не должен выставлять rejected. Это решение принимает только админ. "
            "Для кириллицы используется lengthUTF8, а не length."
        ),
        text_sha256="4" * 64,
    )
    KnowledgeChunk.objects.create(
        document=document,
        ordinal=2,
        heading_path="Restricted",
        start_line=82,
        end_line=83,
        text="SALARY-CANARY скрытый фрагмент",
        text_sha256="5" * 64,
        is_restricted=True,
        restricted_reason="PRIVATE",
    )
    return member, outsider, project, document, public


def test_search_returns_current_cited_section_for_authorized_actor(roles) -> None:
    query_type, search = _search_api()
    member, _, project, document, public = _fixture(roles)

    results = search(
        member,
        query_type(query="rejected только админ", project_id=project.id, limit=5),
    )

    assert len(results) == 1
    result = results[0]
    assert result.document_id == document.id
    assert result.version == "1.0"
    assert result.heading_path == "Правила / Жёсткие инварианты / UTF-8"
    assert (result.start_line, result.end_line) == (73, 81)
    assert result.text == public.text
    assert result.source_name == "ru_language_gate_rules.md"


def test_search_finds_technical_tokens_but_hides_old_and_restricted_chunks(roles) -> None:
    query_type, search = _search_api()
    member, _, _, _, _ = _fixture(roles)

    results = search(member, query_type(query="lengthUTF8", limit=5))

    assert len(results) == 1
    serialized = repr(results)
    assert "lengthUTF8" in serialized
    assert "Старое правило" not in serialized
    assert "SALARY-CANARY" not in serialized


def test_search_returns_nothing_outside_project_grant(roles) -> None:
    query_type, search = _search_api()
    _, outsider, project, _, _ = _fixture(roles)

    results = search(
        outsider,
        query_type(query="lengthUTF8", project_id=project.id, limit=5),
    )

    assert results == []


@pytest.mark.parametrize(
    "values",
    [
        {"query": "", "limit": 5},
        {"query": "policy", "limit": 0},
        {"query": "policy", "limit": 6},
        {"query": "x" * 501, "limit": 5},
    ],
)
def test_search_rejects_unbounded_input(values) -> None:
    query_type, _ = _search_api()

    with pytest.raises(ValueError):
        query_type(**values)
