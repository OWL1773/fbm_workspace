from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from apps.estimates.finance_client import FinanceRateLimited, OwnerAggregate
from fbm_common.finance_dto import TeamCostSummary, TeamEstimateResult

pytestmark = pytest.mark.django_db

PRIVATE_CANARIES = ("876543.21", "123456.79", "salary-canary", "rate-canary")


class FakeFinanceClient:
    def __init__(self, *, rate_limited: bool = False) -> None:
        self.rate_limited = rate_limited
        self.estimate_id = uuid4()
        self.policy_id = uuid4()

    def calculate_team(
        self, *, actor_user_id: UUID, product_id: UUID, period: date
    ) -> TeamEstimateResult:
        del actor_user_id
        if self.rate_limited:
            raise FinanceRateLimited("private details must not propagate")
        return TeamEstimateResult(
            estimate_id=self.estimate_id,
            summary=TeamCostSummary(
                product_id=product_id,
                period=period,
                cost_min=Decimal("950000"),
                cost_max=Decimal("1050000"),
                policy_version=self.policy_id,
            ),
        )

    def owner_result(self, estimate_id: UUID) -> OwnerAggregate:
        raise AssertionError(f"owner boundary was crossed for {estimate_id}")


def test_member_api_persists_and_returns_only_safe_finance_fields(
    roles, authenticated_client, monkeypatch, caplog
) -> None:
    from apps.accounts.models import User
    from apps.estimates import services
    from apps.estimates.models import Estimate

    member = User.objects.create_user(
        email="member@example.test", password="long synthetic password", role=roles["member"]
    )
    fake = FakeFinanceClient()
    monkeypatch.setattr(services, "default_finance_client", lambda: fake)
    client = authenticated_client(member)
    payload = {"product_id": str(uuid4()), "period": "2026-07-01"}

    response = client.post(
        "/api/v1/estimates/",
        data=json.dumps(payload),
        content_type="application/json",
    )

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {
        "id",
        "product_id",
        "period",
        "cost_min",
        "cost_max",
        "currency",
        "policy_version",
    }
    assert Estimate.objects.get().cost_min == Decimal("950000")
    combined = response.content.decode() + caplog.text
    for canary in PRIVATE_CANARIES:
        assert canary.casefold() not in combined.casefold()
    for forbidden in ("exact", "labor", "resource_total", "salary", "rate"):
        assert forbidden not in combined.casefold()


def test_differential_probe_creates_security_alert_without_leaking_reason(
    roles, authenticated_client, monkeypatch
) -> None:
    from apps.accounts.models import User
    from apps.estimates import services
    from apps.security_center.models import SecurityAlert

    member = User.objects.create_user(
        email="probe@example.test", password="long synthetic password", role=roles["member"]
    )
    monkeypatch.setattr(
        services, "default_finance_client", lambda: FakeFinanceClient(rate_limited=True)
    )

    response = authenticated_client(member).post(
        "/api/v1/estimates/",
        data=json.dumps({"product_id": str(uuid4()), "period": "2026-07-01"}),
        content_type="application/json",
    )

    assert response.status_code == 429
    assert response.json() == {"error": "Расчёт временно недоступен"}
    assert SecurityAlert.objects.get().rule_code == "FINANCE_PROBE"
