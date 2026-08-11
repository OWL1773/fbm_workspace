from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pyotp
import pytest
from apps.estimates.finance_client import OwnerAggregate

pytestmark = pytest.mark.django_db


class OwnerFinanceClient:
    def calculate_team(self, **kwargs):
        raise AssertionError(kwargs)

    def owner_result(self, estimate_id: UUID) -> OwnerAggregate:
        return OwnerAggregate(
            estimate_id=estimate_id,
            product_id=uuid4(),
            period=date(2026, 7, 1),
            exact_total=Decimal("1000000.00"),
            labor_total=Decimal("876543.21"),
            resource_total=Decimal("123456.79"),
            contributor_count=4,
            policy_version=uuid4(),
        )


def test_owner_detail_requires_local_origin_and_fresh_step_up(
    roles, authenticated_client, monkeypatch
) -> None:
    from apps.accounts.models import User
    from apps.accounts.services import create_sensitive_session, enroll_totp
    from apps.estimates import services
    from apps.estimates.models import Estimate
    from apps.security.middleware import request_fingerprint
    from django.conf import settings
    from django.test import RequestFactory

    owner = User.objects.create_user(
        email="owner@example.test", password="owner synthetic password", role=roles["owner"]
    )
    enrollment = enroll_totp(owner)
    estimate = Estimate.objects.create(
        finance_snapshot_id=uuid4(),
        product_id=uuid4(),
        period=date(2026, 7, 1),
        cost_min=Decimal("950000"),
        cost_max=Decimal("1050000"),
        policy_version=uuid4(),
        requested_by=owner,
    )
    monkeypatch.setattr(services, "default_finance_client", OwnerFinanceClient)
    client = authenticated_client(owner)
    url = f"/finance/estimates/{estimate.id}/"

    assert client.get(url).status_code == 403
    assert client.get(url, HTTP_X_FBM_FINANCE_ORIGIN="true").status_code == 403

    fingerprint = request_fingerprint(RequestFactory().get("/", REMOTE_ADDR="127.0.0.1"))
    base_session = owner.sessions.get(revoked_at__isnull=True)
    sensitive = create_sensitive_session(
        user=owner,
        base_session=base_session,
        fingerprint=fingerprint,
        password="owner synthetic password",
        totp_code=pyotp.TOTP(enrollment.secret).now(),
    )
    client.cookies[settings.FBM_SENSITIVE_COOKIE_NAME] = sensitive.token

    response = client.get(url, HTTP_X_FBM_FINANCE_ORIGIN="true", HTTP_ACCEPT="text/html")

    assert response.status_code == 200
    assert response["Cache-Control"].startswith("no-store")
    rendered = response.content.decode()
    assert "1 000 000" in rendered or "1000000" in rendered
    assert "876543.21" in rendered
    assert "salary" not in rendered.casefold()
    assert "rate" not in rendered.casefold()


def test_member_can_never_open_owner_detail(roles, authenticated_client, monkeypatch) -> None:
    from apps.accounts.models import User
    from apps.estimates import services
    from apps.estimates.models import Estimate

    member = User.objects.create_user(
        email="not-owner@example.test", password="member synthetic password", role=roles["member"]
    )
    estimate = Estimate.objects.create(
        finance_snapshot_id=uuid4(),
        product_id=uuid4(),
        period=date(2026, 7, 1),
        cost_min=Decimal("950000"),
        cost_max=Decimal("1050000"),
        policy_version=uuid4(),
        requested_by=member,
    )
    monkeypatch.setattr(services, "default_finance_client", OwnerFinanceClient)

    response = authenticated_client(member).get(
        f"/finance/estimates/{estimate.id}/", HTTP_X_FBM_FINANCE_ORIGIN="true"
    )

    assert response.status_code == 403
