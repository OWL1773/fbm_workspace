from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from apps.audit.verify import AuditChainRow, compute_event_hash, verify_rows
from apps.audit.writer import ActorChannel, AuditEventInput, EventStatus, append_audit_event

pytestmark = pytest.mark.django_db


class CapturingRepository:
    def __init__(self) -> None:
        self.payload: dict[str, object] | None = None

    def append(self, payload: dict[str, object]) -> UUID:
        self.payload = payload
        return uuid4()


def test_audit_writer_redacts_sensitive_metadata_before_database() -> None:
    repository = CapturingRepository()

    event_id = append_audit_event(
        AuditEventInput(
            actor_user_id=uuid4(),
            actor_channel=ActorChannel.WEB,
            action="estimate.opened",
            resource_type="estimate",
            status=EventStatus.SUCCESS,
            correlation_id=uuid4(),
            metadata={
                "employee_salary": 350_000,
                "safe": "ok",
                "nested": {"token": "x"},
                "compensation": 350_000,
            },
        ),
        repository=repository,
    )

    assert isinstance(event_id, UUID)
    assert repository.payload is not None
    assert repository.payload["metadata"] == {
        "employee_salary": "[REDACTED]",
        "safe": "ok",
    }


def test_audit_chain_verifier_detects_payload_tamper() -> None:
    first_id = uuid4()
    second_id = uuid4()
    first_timestamp = datetime(2026, 8, 11, 10, 0, tzinfo=UTC)
    second_timestamp = datetime(2026, 8, 11, 10, 1, tzinfo=UTC)
    first_payload = '{"action": "first", "status": "SUCCESS"}'
    first_hash = compute_event_hash(None, first_id, first_timestamp, first_payload)
    second_payload = '{"action": "second", "status": "SUCCESS"}'
    second_hash = compute_event_hash(first_hash, second_id, second_timestamp, second_payload)
    rows = [
        AuditChainRow(1, first_id, first_timestamp, first_payload, None, first_hash),
        AuditChainRow(2, second_id, second_timestamp, second_payload, first_hash, second_hash),
    ]

    assert verify_rows(rows).valid is True
    tampered = [rows[0], AuditChainRow(*rows[1][:-3], '{"action": "tampered"}', *rows[1][-2:])]
    result = verify_rows(tampered)
    assert result.valid is False
    assert result.first_invalid_sequence == 2
