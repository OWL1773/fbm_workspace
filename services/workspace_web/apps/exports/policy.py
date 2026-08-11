from __future__ import annotations

from datetime import timedelta
from enum import StrEnum
from typing import Literal
from uuid import UUID

from django.utils import timezone
from pydantic import BaseModel, ConfigDict, Field, model_validator

from apps.accounts.models import User
from apps.catalog.models import Dataset
from apps.catalog.permissions import can_use_dataset
from apps.catalog.policy import QueryDenied, plan_query
from apps.catalog.query_schema import QueryPlan, SemanticQuery

from .models import ExportRequest

SMALL_EXPORT_ROWS = 500
SMALL_EXPORT_BYTES = 1_000_000
MAX_EXPORTS_PER_HOUR = 5
MAX_EXPORTS_PER_DAY = 10
MAX_CONCURRENT_EXPORTS = 2


class ExportDecision(StrEnum):
    DENY = "DENY"
    ALLOW_SMALL_EXPORT = "ALLOW_SMALL_EXPORT"
    REQUIRE_OWNER_APPROVAL = "REQUIRE_OWNER_APPROVAL"


class ExportCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    query: SemanticQuery
    format: Literal["CSV", "XLSX", "JSONL", "ZIP"]
    reason: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def matching_dataset(self) -> ExportCommand:
        if self.query.dataset_id != self.dataset_id:
            raise ValueError("query and export datasets must match")
        return self


def evaluate_export(actor: User, command: ExportCommand) -> tuple[ExportDecision, QueryPlan]:
    try:
        dataset = Dataset.objects.select_related("source").get(pk=command.dataset_id)
        plan = plan_query(actor, command.query)
    except (Dataset.DoesNotExist, QueryDenied):
        raise QueryDenied("export unavailable") from None
    if not can_use_dataset(actor, dataset, "dataset.export"):
        return ExportDecision.DENY, plan
    now = timezone.now()
    exports = ExportRequest.objects.filter(requested_by=actor)
    if exports.filter(created_at__gte=now - timedelta(days=1)).count() >= MAX_EXPORTS_PER_DAY:
        return ExportDecision.DENY, plan
    if exports.filter(created_at__gte=now - timedelta(hours=1)).count() >= MAX_EXPORTS_PER_HOUR:
        return ExportDecision.DENY, plan
    if exports.filter(
        status__in=(
            ExportRequest.Status.APPROVED,
            ExportRequest.Status.PROCESSING,
        )
    ).count() >= MAX_CONCURRENT_EXPORTS:
        return ExportDecision.DENY, plan
    if (
        dataset.classification == Dataset.Classification.INTERNAL
        and plan.limit <= SMALL_EXPORT_ROWS
        and plan.byte_limit <= SMALL_EXPORT_BYTES
        and command.format != ExportRequest.Format.ZIP
    ):
        return ExportDecision.ALLOW_SMALL_EXPORT, plan
    return ExportDecision.REQUIRE_OWNER_APPROVAL, plan


def decide_export(actor: User, request: ExportCommand) -> ExportDecision:
    try:
        decision, _ = evaluate_export(actor, request)
    except QueryDenied:
        return ExportDecision.DENY
    return decision
