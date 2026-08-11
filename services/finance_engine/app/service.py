from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from fbm_common.finance_dto import TeamEstimateResult
from pydantic import BaseModel, ConfigDict, Field

from .calculator import build_owner_result, build_team_cost_summary
from .crypto import AeadContext, EncryptedRecord, EnvelopeCipher
from .private_types import OwnerEstimateResult, PrivateCostSnapshot
from .repositories import FinanceRepository, SnapshotRecord


class DifferentialProbeDetected(PermissionError):
    pass


class CreateSnapshotCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    product_id: UUID
    period: date
    labor_total: Decimal = Field(ge=0)
    resource_total: Decimal = Field(ge=0)
    contributor_count: int = Field(ge=1)
    actor_user_id: UUID
    reason: str = Field(min_length=1, max_length=500)


class FinanceService:
    def __init__(self, master_key: bytes, repository: FinanceRepository) -> None:
        envelopes = repository.list_envelope_keys()
        if not envelopes:
            raise RuntimeError("finance data key is not initialized")
        self._repository = repository
        self._cipher = EnvelopeCipher(
            master_key,
            envelopes,
            active_version=max(envelopes),
        )

    @staticmethod
    def _context(snapshot_id: UUID, product_id: UUID, period: date) -> AeadContext:
        return AeadContext(
            purpose="private-cost-snapshot",
            record_id=snapshot_id,
            product_id=product_id,
            period=period,
        )

    @staticmethod
    def _checksum(
        snapshot: PrivateCostSnapshot,
        encrypted: EncryptedRecord,
        cost_min: Decimal,
        cost_max: Decimal,
    ) -> str:
        canonical = json.dumps(
            {
                "ciphertext": encrypted.ciphertext.hex(),
                "cost_max": str(cost_max),
                "cost_min": str(cost_min),
                "key_version": encrypted.key_version,
                "nonce": encrypted.nonce.hex(),
                "period": snapshot.period.isoformat(),
                "policy_version": str(snapshot.policy_version),
                "product_id": str(snapshot.product_id),
                "snapshot_id": str(snapshot.id),
            },
            separators=(",", ":"),
            sort_keys=True,
        )
        return hashlib.sha256(canonical.encode()).hexdigest()

    def create_draft(self, command: CreateSnapshotCommand) -> SnapshotRecord:
        policy = self._repository.active_policy()
        private = PrivateCostSnapshot(
            id=uuid4(),
            product_id=command.product_id,
            period=command.period,
            labor_total=command.labor_total,
            resource_total=command.resource_total,
            contributor_count=command.contributor_count,
            policy_version=policy.id,
        )
        summary = build_team_cost_summary(private, policy)
        context = self._context(private.id, private.product_id, private.period)
        encrypted = self._cipher.encrypt_json(private.model_dump(mode="json"), context)
        record = SnapshotRecord(
            id=private.id,
            product_id=private.product_id,
            period=private.period,
            policy_version_id=policy.id,
            encrypted=encrypted,
            team_summary=summary,
            contributor_count=private.contributor_count,
            actor_user_id=command.actor_user_id,
            reason=command.reason,
            checksum=self._checksum(private, encrypted, summary.cost_min, summary.cost_max),
        )
        self._repository.insert_snapshot(record)
        return record

    def get_team_summary(
        self, *, actor_user_id: UUID, product_id: UUID, period: date
    ) -> TeamEstimateResult:
        policy = self._repository.active_policy()
        fingerprint = hashlib.sha256(f"{product_id}:{period.isoformat()}".encode()).hexdigest()
        hourly_count, near_count = self._repository.register_probe(
            actor_user_id,
            product_id,
            period,
            fingerprint,
        )
        if (
            hourly_count > policy.max_team_queries_per_hour
            or near_count > policy.near_identical_limit
        ):
            raise DifferentialProbeDetected("team finance query denied")
        snapshot = self._repository.get_approved_snapshot(product_id, period)
        return TeamEstimateResult(estimate_id=snapshot.id, summary=snapshot.team_summary)

    def get_owner_result(self, snapshot_id: UUID) -> OwnerEstimateResult:
        snapshot = self._repository.get_snapshot(snapshot_id)
        if snapshot.status != "APPROVED":
            raise LookupError("finance snapshot unavailable")
        context = self._context(snapshot.id, snapshot.product_id, snapshot.period)
        payload = self._cipher.decrypt_json(snapshot.encrypted, context)
        private = PrivateCostSnapshot.model_validate(payload)
        expected = self._checksum(
            private,
            snapshot.encrypted,
            snapshot.team_summary.cost_min,
            snapshot.team_summary.cost_max,
        )
        if expected != snapshot.checksum:
            raise ValueError("finance snapshot integrity check failed")
        return build_owner_result(private)
