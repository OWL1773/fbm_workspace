"""Strict event contracts shared by the hook client, collector, and viewer."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

Identifier = Annotated[str, Field(min_length=1, max_length=256)]
Sha256Hex = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class StrictFrozenModel(BaseModel):
    """Base contract that rejects wire-format drift and mutation."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class HookEventName(StrEnum):
    SESSION_START = "SessionStart"
    SESSION_END = "SessionEnd"
    USER_PROMPT_SUBMIT = "UserPromptSubmit"
    STOP = "Stop"
    PRE_TOOL_USE = "PreToolUse"
    POST_TOOL_USE = "PostToolUse"
    PERMISSION_REQUEST = "PermissionRequest"
    PRE_COMPACT = "PreCompact"
    POST_COMPACT = "PostCompact"
    SUBAGENT_START = "SubagentStart"
    SUBAGENT_STOP = "SubagentStop"


class HookEvent(StrictFrozenModel):
    schema_version: Annotated[int, Field(ge=1)] = 1
    event_name: HookEventName
    session_id: Identifier
    cwd: Annotated[str, Field(min_length=1, max_length=4096)]
    payload: dict[str, object]
    payload_bytes: Annotated[int, Field(ge=0)]
    turn_id: Identifier | None = None
    tool_use_id: Identifier | None = None
    model: Identifier | None = None
    permission_mode: Identifier | None = None


class StoredEvent(StrictFrozenModel):
    schema_version: Annotated[int, Field(ge=1)] = 1
    sequence: Annotated[int, Field(ge=1)]
    received_at: datetime
    actor: Identifier
    peer_uid: Annotated[int, Field(ge=0)]
    event: HookEvent
    previous_hash: Sha256Hex | None
    event_hash: Sha256Hex

    @field_validator("received_at")
    @classmethod
    def require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("received_at must be timezone-aware")
        return value.astimezone(UTC)


class CollectorReceipt(StrictFrozenModel):
    sequence: Annotated[int, Field(ge=1)]
    event_hash: Sha256Hex


class TranscriptSnapshot(StrictFrozenModel):
    schema_version: Annotated[int, Field(ge=1)] = 1
    parser: Annotated[str, Field(min_length=1, max_length=32)]
    source_bytes: Annotated[int, Field(ge=0)]
    source_sha256: Sha256Hex
    content: object | None = None
    truncated: bool = False
    opaque: bool = False
    error_type: Annotated[str, Field(min_length=1, max_length=128)] | None = None


class VerificationResult(StrictFrozenModel):
    valid: bool
    checked_events: Annotated[int, Field(ge=0)]
    first_invalid_sequence: Annotated[int, Field(ge=1)] | None = None
    first_invalid_path: str | None = None
    reason: Annotated[str, Field(min_length=1, max_length=256)] | None = None
