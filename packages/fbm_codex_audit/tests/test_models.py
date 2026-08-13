from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fbm_codex_audit.models import (
    CollectorReceipt,
    HookEvent,
    HookEventName,
    StoredEvent,
    TranscriptSnapshot,
    VerificationResult,
)
from pydantic import ValidationError


def _hook_payload() -> dict[str, object]:
    return {
        "schema_version": 1,
        "event_name": "UserPromptSubmit",
        "session_id": "session-1",
        "cwd": "/srv/fbm/project",
        "payload": {"prompt": "Расскажи о проекте"},
        "payload_bytes": 42,
    }


def test_hook_event_accepts_documented_strict_contract() -> None:
    event = HookEvent.model_validate(_hook_payload())

    assert event.event_name == HookEventName.USER_PROMPT_SUBMIT
    assert event.payload == {"prompt": "Расскажи о проекте"}


@pytest.mark.parametrize(
    "change",
    [
        {"event_name": "Unknown"},
        {"unexpected": True},
        {"payload_bytes": -1},
        {"session_id": ""},
        {"session_id": "s" * 257},
    ],
)
def test_hook_event_rejects_invalid_contract(change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        HookEvent.model_validate({**_hook_payload(), **change})


def test_stored_event_requires_timezone_aware_utc_timestamp() -> None:
    stored = StoredEvent.model_validate(
        {
            "schema_version": 1,
            "sequence": 1,
            "received_at": "2026-08-13T12:00:00Z",
            "actor": "reader-one",
            "peer_uid": 22001,
            "event": _hook_payload(),
            "previous_hash": None,
            "event_hash": "a" * 64,
        }
    )

    assert stored.received_at == datetime(2026, 8, 13, 12, tzinfo=UTC)
    with pytest.raises(ValidationError):
        StoredEvent.model_validate(
            {
                **stored.model_dump(mode="json"),
                "received_at": "2026-08-13T12:00:00",
            }
        )


def test_public_models_are_frozen_and_forbid_extra_fields() -> None:
    receipt = CollectorReceipt(sequence=1, event_hash="b" * 64)
    snapshot = TranscriptSnapshot(
        schema_version=1,
        parser="jsonl",
        source_bytes=4,
        source_sha256="c" * 64,
        content=[{"type": "message"}],
    )
    verification = VerificationResult(valid=True, checked_events=1)

    with pytest.raises(ValidationError):
        CollectorReceipt.model_validate({**receipt.model_dump(), "extra": 1})
    with pytest.raises(ValidationError):
        TranscriptSnapshot.model_validate({**snapshot.model_dump(), "extra": 1})
    with pytest.raises(ValidationError):
        VerificationResult.model_validate({**verification.model_dump(), "extra": 1})
    with pytest.raises(ValidationError):
        receipt.sequence = 2
