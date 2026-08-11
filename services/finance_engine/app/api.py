import hmac
from datetime import date
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fbm_common.finance_dto import TeamEstimateResult
from pydantic import BaseModel, ConfigDict

from .config import FinanceSettings, load_master_key, load_token
from .private_types import OwnerEstimateResult
from .repositories import PostgresFinanceRepository
from .service import DifferentialProbeDetected, FinanceService


class TeamEstimateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    actor_user_id: UUID
    product_id: UUID
    period: date


@lru_cache(maxsize=1)
def _production_dependencies() -> tuple[FinanceService, str]:
    settings = FinanceSettings.from_environment()
    repository = PostgresFinanceRepository(settings.database_url)
    service = FinanceService(load_master_key(settings.master_key_file), repository)
    return service, load_token(settings.internal_token_file)


def create_app(
    *, service: FinanceService | None = None, internal_token: str | None = None
) -> FastAPI:
    app = FastAPI(
        title="FBM Finance Engine",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    def dependencies() -> tuple[FinanceService, str]:
        if service is not None and internal_token is not None:
            return service, internal_token
        return _production_dependencies()

    def authorize(authorization: Annotated[str | None, Header()] = None) -> FinanceService:
        current_service, expected_token = dependencies()
        scheme, _, credential = (authorization or "").partition(" ")
        if scheme.casefold() != "bearer" or not hmac.compare_digest(
            credential.encode("utf-8"), expected_token.encode("utf-8")
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return current_service

    AuthorizedService = Annotated[FinanceService, Depends(authorize)]

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post(
        "/internal/v1/estimates/calculate-team",
        response_model=TeamEstimateResult,
        response_model_exclude_none=True,
    )
    def calculate_team(
        request: TeamEstimateRequest,
        finance: AuthorizedService,
    ) -> TeamEstimateResult:
        try:
            return finance.get_team_summary(
                actor_user_id=request.actor_user_id,
                product_id=request.product_id,
                period=request.period,
            )
        except DifferentialProbeDetected as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="finance query temporarily unavailable",
            ) from exc
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found") from exc

    @app.post(
        "/internal/v1/estimates/{estimate_id}/owner-result",
        response_model=OwnerEstimateResult,
        response_model_exclude_none=True,
    )
    def owner_result(estimate_id: UUID, finance: AuthorizedService) -> OwnerEstimateResult:
        try:
            return finance.get_owner_result(estimate_id)
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found") from exc

    return app
