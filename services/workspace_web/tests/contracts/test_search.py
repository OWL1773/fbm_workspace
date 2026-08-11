from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from apps.accounts.models import ProjectPermission, User
from apps.contracts.models import Contract, ContractChunk, ContractDocument
from apps.contracts.services import ContractSearchQuery, search_contracts
from apps.files.models import Attachment
from apps.workspace.models import Client, Project, ProjectMember
from django.db import IntegrityError, transaction

pytestmark = pytest.mark.django_db


def _project_with_member(roles):
    owner = User.objects.create_user(email="contract-owner@example.test", role=roles["owner"])
    member = User.objects.create_user(email="contract-member@example.test", role=roles["member"])
    outsider = User.objects.create_user(
        email="contract-outsider@example.test", role=roles["member"]
    )
    project = Project.objects.create(
        client=Client.objects.create(name="Внутренние проекты", slug="internal-contracts"),
        name="Договоры",
        code="CONTRACTS",
        created_by=owner,
    )
    ProjectMember.objects.create(project=project, user=member)
    ProjectPermission.objects.create(
        project_id=project.id,
        user=member,
        permission=roles["permissions"]["project.view"],
    )
    return owner, member, outsider, project


def _document(project: Project, owner: User, *, sha256: str = "a" * 64) -> ContractDocument:
    contract = Contract.objects.create(
        project=project,
        title="Поддержка аналитической платформы",
        normalized_number="VK-2026-17",
        counterparty="ООО Синтетический контрагент",
        signed_on=date(2026, 1, 10),
        valid_from=date(2026, 1, 10),
        valid_until=date(2026, 12, 31),
        subject="Техническая поддержка платформы",
        total_amount=Decimal("1200000.00"),
        currency="RUB",
        key_terms={"payment_terms": "Ежемесячно после приёмки"},
        risks=["Автопродление при отсутствии уведомления"],
    )
    attachment = Attachment.objects.create(
        project=project,
        uploaded_by=owner,
        original_name="synthetic-contract.pdf",
        object_key=f"clean/{sha256}",
        declared_mime="application/pdf",
        detected_mime="application/pdf",
        size_bytes=128,
        sha256=sha256,
        status=Attachment.Status.CLEAN,
    )
    return ContractDocument.objects.create(
        project=project,
        contract=contract,
        attachment=attachment,
        title="Договор VK-2026-17",
        kind=ContractDocument.Kind.CONTRACT,
        document_date=date(2026, 1, 10),
        sha256=sha256,
        extraction_method=ContractDocument.ExtractionMethod.TEXT,
        extraction_status=ContractDocument.ExtractionStatus.READY,
        extraction_quality=Decimal("0.99"),
        locator_count=2,
        structured_metadata={
            "payment_terms": "Ежемесячно после подписания акта",
            "termination": "Уведомление за 30 дней",
            "unapproved_private_field": "не должен сериализоваться",
        },
    )


def test_search_returns_allowlisted_card_and_source_locators_for_member(roles) -> None:
    owner, member, _, project = _project_with_member(roles)
    document = _document(project, owner)
    ContractChunk.objects.create(
        document=document,
        locator_type=ContractChunk.LocatorType.PAGE,
        locator="7",
        ordinal=1,
        text="Исполнитель обеспечивает техническую поддержку платформы каждый месяц.",
        text_sha256="b" * 64,
    )
    ContractChunk.objects.create(
        document=document,
        locator_type=ContractChunk.LocatorType.PAGE,
        locator="11",
        ordinal=2,
        text="SALARY-CANARY персональная зарплата руководителя",
        text_sha256="c" * 64,
        is_restricted=True,
        restricted_reason="PERSONAL_COMPENSATION",
    )

    results = search_contracts(member, ContractSearchQuery(query="техническая поддержка"))

    assert len(results) == 1
    result = results[0]
    assert result.contract_number == "VK-2026-17"
    assert result.counterparty == "ООО Синтетический контрагент"
    assert result.total_amount == "1200000.00"
    assert result.metadata == {
        "payment_terms": "Ежемесячно после подписания акта",
        "termination": "Уведомление за 30 дней",
    }
    assert [(snippet.locator_type, snippet.locator) for snippet in result.snippets] == [
        ("PAGE", "7")
    ]
    serialized = repr(result)
    assert "SALARY-CANARY" not in serialized
    assert "unapproved_private_field" not in serialized
    assert "object_key" not in serialized


def test_search_denies_documents_without_project_permission_and_filters_year(roles) -> None:
    owner, member, outsider, project = _project_with_member(roles)
    document = _document(project, owner)
    ContractChunk.objects.create(
        document=document,
        locator_type=ContractChunk.LocatorType.PAGE,
        locator="1",
        ordinal=1,
        text="Синтетический договор поддержки",
        text_sha256="d" * 64,
    )

    assert search_contracts(outsider, ContractSearchQuery(query="поддержки")) == []
    assert search_contracts(member, ContractSearchQuery(query="поддержки", year=2025)) == []
    assert len(search_contracts(member, ContractSearchQuery(query="поддержки", year=2026))) == 1


def test_document_sha_is_unique_inside_project(roles) -> None:
    owner, _, _, project = _project_with_member(roles)
    first = _document(project, owner)
    second_contract = Contract.objects.create(project=project, title="Второй договор")
    second_attachment = Attachment.objects.create(
        project=project,
        uploaded_by=owner,
        original_name="duplicate.pdf",
        object_key="clean/duplicate",
        declared_mime="application/pdf",
        detected_mime="application/pdf",
        size_bytes=128,
        sha256=first.sha256,
        status=Attachment.Status.CLEAN,
    )

    with pytest.raises(IntegrityError), transaction.atomic():
        ContractDocument.objects.create(
            project=project,
            contract=second_contract,
            attachment=second_attachment,
            title="Дубликат",
            kind=ContractDocument.Kind.CONTRACT,
            sha256=first.sha256,
        )


@pytest.mark.parametrize(
    "query",
    [
        ContractSearchQuery(query="договор", limit=1),
        ContractSearchQuery(query="", document_kind="ACT", limit=5),
    ],
)
def test_search_query_accepts_only_bounded_requests(query) -> None:
    assert 1 <= query.limit <= 5


@pytest.mark.parametrize(
    "kwargs",
    [
        {"query": "договор", "limit": 0},
        {"query": "договор", "limit": 6},
        {"query": "x" * 501},
        {"query": "", "document_kind": None, "contract_id": None},
    ],
)
def test_search_query_rejects_unbounded_requests(kwargs) -> None:
    with pytest.raises(ValueError):
        ContractSearchQuery(**kwargs)
