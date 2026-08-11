from __future__ import annotations

from collections.abc import Callable
from datetime import date
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import connections
from fbm_common.correlation import new_correlation_id

from apps.accounts.models import User
from apps.audit.writer import ActorChannel, AuditEventInput, EventStatus, append_audit_event
from apps.security.permissions import authorize
from apps.security_center.rules import evaluate_security_rules

from .finance_client import (
    FinanceClient,
    FinanceRateLimited,
    OwnerAggregate,
    default_finance_client,
)
from .models import Estimate

AuditSink = Callable[[AuditEventInput], object]


def _record(event: AuditEventInput, audit_sink: AuditSink | None) -> None:
    if audit_sink is not None:
        audit_sink(event)
    elif "audit_writer" in connections.databases:
        append_audit_event(event)


def request_team_estimate(
    *,
    actor: User,
    product_id: UUID,
    period: date,
    client: FinanceClient | None = None,
    audit_sink: AuditSink | None = None,
    actor_channel: ActorChannel = ActorChannel.API,
    correlation_id: UUID | None = None,
) -> Estimate:
    if not authorize(actor, "finance.summary", None).allowed:
        raise PermissionDenied("finance summary denied")
    event_correlation_id = correlation_id or new_correlation_id()
    finance = client or default_finance_client()
    try:
        result = finance.calculate_team(
            actor_user_id=actor.id,
            product_id=product_id,
            period=period,
        )
    except FinanceRateLimited:
        event = AuditEventInput(
            actor_user_id=actor.id,
            actor_channel=actor_channel,
            action="finance.differential_probe",
            resource_type="estimate",
            status=EventStatus.DENIED,
            correlation_id=event_correlation_id,
            metadata={"product_id": str(product_id), "period": period.isoformat()},
        )
        _record(event, audit_sink)
        evaluate_security_rules(event)
        raise
    summary = result.summary
    estimate, created = Estimate.objects.get_or_create(
        finance_snapshot_id=result.estimate_id,
        defaults={
            "product_id": summary.product_id,
            "period": summary.period,
            "cost_min": summary.cost_min,
            "cost_max": summary.cost_max,
            "currency": summary.currency,
            "policy_version": summary.policy_version,
            "requested_by": actor,
        },
    )
    if not created and (
        estimate.product_id != summary.product_id
        or estimate.period != summary.period
        or estimate.cost_min != summary.cost_min
        or estimate.cost_max != summary.cost_max
        or estimate.policy_version != summary.policy_version
    ):
        raise FinanceRateLimited("finance result identity conflict")
    _record(
        AuditEventInput(
            actor_user_id=actor.id,
            actor_channel=actor_channel,
            action="finance.summary.viewed",
            resource_type="estimate",
            resource_id=estimate.id,
            status=EventStatus.SUCCESS,
            correlation_id=event_correlation_id,
            metadata={
                "estimate_id": str(estimate.finance_snapshot_id),
                "product_id": str(summary.product_id),
                "period": summary.period.isoformat(),
                "policy_version": str(summary.policy_version),
                "safe": True,
            },
        ),
        audit_sink,
    )
    return estimate


def request_owner_result(
    *,
    actor: User,
    estimate: Estimate,
    client: FinanceClient | None = None,
    audit_sink: AuditSink | None = None,
) -> OwnerAggregate:
    if actor.role.code != "OWNER" or not authorize(actor, "finance.detail", None).allowed:
        raise PermissionDenied("owner finance detail denied")
    result = (client or default_finance_client()).owner_result(estimate.finance_snapshot_id)
    _record(
        AuditEventInput(
            actor_user_id=actor.id,
            actor_channel=ActorChannel.WEB,
            action="finance.detail.viewed",
            resource_type="estimate",
            resource_id=estimate.id,
            status=EventStatus.SUCCESS,
            correlation_id=new_correlation_id(),
            metadata={
                "estimate_id": str(estimate.finance_snapshot_id),
                "product_id": str(estimate.product_id),
                "period": estimate.period.isoformat(),
                "policy_version": str(estimate.policy_version),
            },
        ),
        audit_sink,
    )
    return result
