from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import NamedTuple
from uuid import UUID

from django.db import connections
from pydantic import BaseModel


class AuditChainRow(NamedTuple):
    sequence_no: int
    event_id: UUID
    timestamp: datetime
    payload_text: str
    previous_event_hash: str | None
    event_hash: str


class AuditVerificationResult(BaseModel):
    valid: bool
    checked_events: int
    first_invalid_sequence: int | None = None


def compute_event_hash(
    previous_hash: str | None,
    event_id: UUID,
    timestamp: datetime,
    payload_text: str,
) -> str:
    canonical_timestamp = timestamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    value = f"{previous_hash or ''}{event_id}{canonical_timestamp}{payload_text}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def verify_rows(rows: list[AuditChainRow]) -> AuditVerificationResult:
    expected_previous: str | None = None
    previous_sequence = 0
    for checked, row in enumerate(rows, start=1):
        expected = compute_event_hash(
            expected_previous, row.event_id, row.timestamp, row.payload_text
        )
        if (
            row.sequence_no <= previous_sequence
            or row.previous_event_hash != expected_previous
            or row.event_hash != expected
        ):
            return AuditVerificationResult(
                valid=False,
                checked_events=checked,
                first_invalid_sequence=row.sequence_no,
            )
        previous_sequence = row.sequence_no
        expected_previous = row.event_hash
    return AuditVerificationResult(valid=True, checked_events=len(rows))


def verify_audit_chain() -> AuditVerificationResult:
    with connections["audit_reader"].cursor() as cursor:
        cursor.execute(
            "SELECT sequence_no, id, timestamp, payload::text, previous_event_hash, event_hash "
            "FROM audit.event ORDER BY sequence_no"
        )
        rows = [AuditChainRow(*row) for row in cursor.fetchall()]
    return verify_rows(rows)
