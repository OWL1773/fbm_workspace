from __future__ import annotations

import hashlib
import hmac
import os
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID

import httpx
from django.conf import settings
from fbm_common.finance_dto import TeamEstimateResult
from pydantic import BaseModel, ConfigDict


class FinanceUnavailable(RuntimeError):
    pass


class FinanceRateLimited(FinanceUnavailable):
    pass


class OwnerAggregate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    estimate_id: UUID
    product_id: UUID
    period: date
    exact_total: Decimal
    labor_total: Decimal
    resource_total: Decimal
    contributor_count: int
    currency: Literal["RUB"] = "RUB"
    policy_version: UUID


class FinanceClient(Protocol):
    def calculate_team(
        self, *, actor_user_id: UUID, product_id: UUID, period: date
    ) -> TeamEstimateResult: ...

    def owner_result(self, estimate_id: UUID) -> OwnerAggregate: ...


def _read_token(path: Path) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise FinanceUnavailable("finance credentials unavailable") from exc
    try:
        raw = os.read(descriptor, 16_385).strip()
    finally:
        os.close(descriptor)
    try:
        token = raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise FinanceUnavailable("finance credentials unavailable") from exc
    if len(raw) > 16_384 or len(token) < 32 or any(character.isspace() for character in token):
        raise FinanceUnavailable("finance credentials unavailable")
    return token


class HttpFinanceClient:
    def __init__(self, *, base_url: str, token: str, timeout_seconds: float = 5.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout_seconds

    def __repr__(self) -> str:
        return f"HttpFinanceClient(base_url={self._base_url!r})"

    def _post(self, path: str, payload: dict[str, str] | None = None) -> httpx.Response:
        try:
            response = httpx.post(
                f"{self._base_url}{path}",
                json=payload,
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise FinanceUnavailable("finance service unavailable") from exc
        if response.status_code == 429:
            raise FinanceRateLimited("finance query denied")
        if response.status_code >= 400:
            raise FinanceUnavailable("finance service unavailable")
        return response

    def calculate_team(
        self, *, actor_user_id: UUID, product_id: UUID, period: date
    ) -> TeamEstimateResult:
        response = self._post(
            "/internal/v1/estimates/calculate-team",
            {
                "actor_user_id": str(actor_user_id),
                "product_id": str(product_id),
                "period": period.isoformat(),
            },
        )
        return TeamEstimateResult.model_validate(response.json())

    def owner_result(self, estimate_id: UUID) -> OwnerAggregate:
        response = self._post(f"/internal/v1/estimates/{estimate_id}/owner-result")
        return OwnerAggregate.model_validate(response.json())


def default_finance_client() -> FinanceClient:
    token = _read_token(Path(settings.FINANCE_INTERNAL_TOKEN_FILE))
    expected_digest = settings.FINANCE_INTERNAL_TOKEN_SHA256
    if expected_digest and not hmac.compare_digest(
        hashlib.sha256(token.encode()).hexdigest(), expected_digest
    ):
        raise FinanceUnavailable("finance credentials unavailable")
    return HttpFinanceClient(base_url=settings.FINANCE_ENGINE_URL, token=token)
