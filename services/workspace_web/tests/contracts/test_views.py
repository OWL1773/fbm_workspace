from __future__ import annotations

from datetime import date

import pytest
from apps.accounts.models import ProjectPermission, User
from apps.contracts.models import Contract, ContractChunk, ContractDocument
from apps.files.models import Attachment
from apps.workspace.models import Client, Project, ProjectMember
from django.urls import reverse

pytestmark = pytest.mark.django_db


def _knowledge_fixture(roles):
    owner = User.objects.create_user(email="web-owner@example.test", role=roles["owner"])
    member = User.objects.create_user(email="web-member@example.test", role=roles["member"])
    outsider = User.objects.create_user(email="web-outsider@example.test", role=roles["member"])
    project = Project.objects.create(
        client=Client.objects.create(name="Внутренние проекты", slug="web-contracts"),
        name="Договоры",
        code="CONTRACTS-WEB",
        created_by=owner,
    )
    ProjectMember.objects.create(project=project, user=member)
    ProjectPermission.objects.create(
        project_id=project.id,
        user=member,
        permission=roles["permissions"]["project.view"],
    )
    contract = Contract.objects.create(
        project=project,
        family_key="WEB-1",
        title="Поддержка сайта",
        normalized_number="WEB-1",
        counterparty="ООО Веб",
        signed_on=date(2026, 2, 1),
        subject="Поддержка сайта maxstat.test",
        key_terms={"payment_terms": "Ежемесячно"},
    )
    attachment = Attachment.objects.create(
        project=project,
        uploaded_by=owner,
        original_name="договор-web-1.pdf",
        object_key="clean/web-1",
        declared_mime="application/pdf",
        detected_mime="application/pdf",
        size_bytes=100,
        sha256="e" * 64,
        status=Attachment.Status.CLEAN,
    )
    document = ContractDocument.objects.create(
        project=project,
        contract=contract,
        attachment=attachment,
        title="Договор WEB-1",
        kind=ContractDocument.Kind.CONTRACT,
        document_date=date(2026, 2, 1),
        sha256="e" * 64,
        extraction_method=ContractDocument.ExtractionMethod.TEXT,
        extraction_status=ContractDocument.ExtractionStatus.READY,
        locator_count=1,
        structured_metadata={"payment_terms": "Ежемесячно после акта"},
    )
    ContractChunk.objects.create(
        document=document,
        locator_type=ContractChunk.LocatorType.PAGE,
        locator="4",
        ordinal=1,
        text="Поддержка сайта оказывается ежемесячно.",
        text_sha256="f" * 64,
    )
    return owner, member, outsider, contract, document


def test_member_can_search_contracts_and_open_cited_detail(
    roles, authenticated_client
) -> None:
    _, member, _, contract, document = _knowledge_fixture(roles)
    client = authenticated_client(member)

    listing = client.get(reverse("contracts:index"), {"q": "поддержка сайта"})
    detail = client.get(reverse("contracts:detail", kwargs={"contract_id": contract.id}))

    assert listing.status_code == 200
    assert "Договор WEB-1" in listing.content.decode()
    assert "Страница 4" in listing.content.decode()
    assert detail.status_code == 200
    rendered = detail.content.decode()
    assert "ООО Веб" in rendered
    assert "Ежемесячно после акта" in rendered
    assert reverse("files:download", kwargs={"attachment_id": document.attachment_id}) in rendered
    assert detail.headers["Cache-Control"] == "no-store, max-age=0"


def test_outsider_gets_no_contract_listing_and_generic_detail_404(
    roles, authenticated_client
) -> None:
    _, _, outsider, contract, _ = _knowledge_fixture(roles)
    client = authenticated_client(outsider)

    listing = client.get(reverse("contracts:index"), {"q": "поддержка"})
    detail = client.get(reverse("contracts:detail", kwargs={"contract_id": contract.id}))

    assert listing.status_code == 200
    assert "Договор WEB-1" not in listing.content.decode()
    assert detail.status_code == 404


def test_member_cannot_see_restricted_contract_document(roles, authenticated_client) -> None:
    _, member, _, contract, document = _knowledge_fixture(roles)
    document.mcp_visible = False
    document.restricted_reason = "PERSONAL_COMPENSATION"
    document.save(update_fields=("mcp_visible", "restricted_reason"))

    response = authenticated_client(member).get(
        reverse("contracts:detail", kwargs={"contract_id": contract.id})
    )

    assert response.status_code == 404
