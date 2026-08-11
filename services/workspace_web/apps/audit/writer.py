from __future__ import annotations

import json
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from django.db import connections
from fbm_common.redaction import REDACTED, redact_mapping
from pydantic import BaseModel, Field

AUDIT_METADATA_ALLOWED_KEYS = frozenset(
    {
        "affected_users",
        "attempts",
        "byte_count",
        "checked_events",
        "client_id",
        "decision",
        "detected_mime",
        "duration_ms",
        "error_code",
        "estimate_id",
        "export_id",
        "first_invalid_sequence",
        "fingerprint_hash",
        "grant_id",
        "ip_hash",
        "object_count",
        "period",
        "policy_version",
        "product_id",
        "project_id",
        "query_fingerprint",
        "request_id",
        "row_count",
        "safe",
        "scan_result",
        "scope",
        "sha256",
        "size_bytes",
        "source_type",
        "status_code",
        "test",
    }
)


class ActorChannel(StrEnum):
    WEB = "WEB"
    API = "API"
    MCP = "MCP"
    WORKER = "WORKER"
    SYSTEM = "SYSTEM"


class EventStatus(StrEnum):
    SUCCESS = "SUCCESS"
    DENIED = "DENIED"
    FAILED = "FAILED"


class AuditEventInput(BaseModel):
    actor_user_id: UUID | None
    actor_channel: ActorChannel
    action: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9_.-]+$")
    resource_type: str = Field(min_length=1, max_length=100)
    resource_id: UUID | None = None
    status: EventStatus
    correlation_id: UUID
    metadata: dict[str, object] = Field(default_factory=dict)


class AuditRepository(Protocol):
    def append(self, payload: dict[str, object]) -> UUID: ...


class DjangoAuditRepository:
    def append(self, payload: dict[str, object]) -> UUID:
        with connections["audit_writer"].cursor() as cursor:
            cursor.execute("SELECT audit.append_event(%s::jsonb)", [json.dumps(payload)])
            row = cursor.fetchone()
        if row is None or not isinstance(row[0], UUID):
            raise RuntimeError("audit database did not return an event id")
        return row[0]


def sanitize_audit_metadata(metadata: dict[str, object]) -> dict[str, object]:
    redacted = redact_mapping(metadata)
    return {
        key: value
        for key, value in redacted.items()
        if key in AUDIT_METADATA_ALLOWED_KEYS or value == REDACTED
    }


def append_audit_event(
    event: AuditEventInput, *, repository: AuditRepository | None = None
) -> UUID:
    payload = event.model_dump(mode="json")
    payload["metadata"] = sanitize_audit_metadata(event.metadata)
    return (repository or DjangoAuditRepository()).append(payload)
