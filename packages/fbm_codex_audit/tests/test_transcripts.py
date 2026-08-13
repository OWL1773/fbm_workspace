from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path

import pytest
from fbm_codex_audit.errors import ArchiveSecurityError
from fbm_codex_audit.redaction import RedactionPolicy
from fbm_codex_audit.transcripts import snapshot_transcript

FIXTURE = Path(__file__).parent / "fixtures" / "transcript.jsonl"
SYNTHETIC_SECRETS = (
    "sk-test-SYNTHETIC-123456789",
    "synthetic-cookie-value",
    "SyntheticPassword123!",
    "synthetic-access-token",
    "synthetic-refresh-token",
    "synthetic-database-password",
    "JBSWY3DPEHPK3PXP",
    "ABCD-EFGH-IJKL",
    "synthetic-finance-key",
    "SYNTHETIC_PRIVATE_KEY_BODY",
)


def test_snapshot_parses_jsonl_nested_blocks_and_unknown_fields() -> None:
    raw = FIXTURE.read_bytes()

    snapshot = snapshot_transcript(FIXTURE, expected_uid=os.getuid())

    assert snapshot.schema_version == 1
    assert snapshot.parser == "jsonl"
    assert snapshot.source_bytes == len(raw)
    assert snapshot.source_sha256 == hashlib.sha256(raw).hexdigest()
    assert snapshot.opaque is False
    assert snapshot.truncated is False
    assert isinstance(snapshot.content, list)
    assert snapshot.content[0]["content"][0]["text"] == "Что умеет проект?"
    assert snapshot.content[0]["unknown_future_field"] == "preserve-me"


def test_snapshot_parses_one_json_document(tmp_path: Path) -> None:
    path = tmp_path / "transcript.json"
    document = {"messages": [{"role": "user", "content": "Привет"}]}
    path.write_text(json.dumps(document, ensure_ascii=False))

    snapshot = snapshot_transcript(path, expected_uid=os.getuid())

    assert snapshot.parser == "json"
    assert snapshot.content == document


def test_snapshot_redacts_every_secret_and_marks_text_truncation(tmp_path: Path) -> None:
    path = tmp_path / "transcript.json"
    document = {
        "authorization": SYNTHETIC_SECRETS[0],
        "cookie": SYNTHETIC_SECRETS[1],
        "password": SYNTHETIC_SECRETS[2],
        "content": [
            {
                "type": "text",
                "text": (
                    "access_token=synthetic-access-token\n"
                    "refresh_token=synthetic-refresh-token\n"
                    "postgresql://reader:synthetic-database-password@db.invalid/fbm\n"
                    "totp_secret=JBSWY3DPEHPK3PXP\n"
                    "recovery_code=ABCD-EFGH-IJKL\n"
                    "finance_key=synthetic-finance-key\n"
                    "-----BEGIN PRIVATE KEY-----\n"
                    "SYNTHETIC_PRIVATE_KEY_BODY\n"
                    "-----END PRIVATE KEY-----"
                ),
            },
            {"type": "text", "text": "длинный разрешённый текст"},
        ],
    }
    path.write_text(json.dumps(document, ensure_ascii=False))

    snapshot = snapshot_transcript(
        path,
        expected_uid=os.getuid(),
        policy=RedactionPolicy(max_text_bytes=20),
    )

    serialized = json.dumps(snapshot.model_dump(mode="json"), ensure_ascii=False)
    assert snapshot.truncated is True
    assert all(secret not in serialized for secret in SYNTHETIC_SECRETS)
    assert "[REDACTED" in serialized


def test_snapshot_replaces_base64_binary_block_with_metadata(tmp_path: Path) -> None:
    path = tmp_path / "transcript.json"
    binary = b"not-a-real-png"
    path.write_text(
        json.dumps(
            {
                "content": [
                    {
                        "type": "image",
                        "mime_type": "image/png",
                        "data": base64.b64encode(binary).decode("ascii"),
                    }
                ]
            }
        )
    )

    snapshot = snapshot_transcript(path, expected_uid=os.getuid())

    assert snapshot.content["content"][0] == {
        "type": "image",
        "mime_type": "image/png",
        "binary_bytes": len(binary),
        "sha256": hashlib.sha256(binary).hexdigest(),
    }


def test_snapshot_never_preserves_invalid_binary_payload(tmp_path: Path) -> None:
    path = tmp_path / "transcript.json"
    sentinel = "NOT-BASE64-SENSITIVE-BINARY"
    path.write_text(
        json.dumps(
            {
                "type": "image",
                "mime_type": "image/png",
                "data": sentinel,
            }
        )
    )

    snapshot = snapshot_transcript(path, expected_uid=os.getuid())

    serialized = snapshot.model_dump_json()
    assert sentinel not in serialized
    assert snapshot.content["binary_encoding"] == "invalid-base64"


def test_malformed_transcript_returns_only_opaque_evidence(tmp_path: Path) -> None:
    path = tmp_path / "broken.jsonl"
    raw = b'{"prompt":"SENSITIVE-MALFORMED-SENTINEL"\n'
    path.write_bytes(raw)

    snapshot = snapshot_transcript(path, expected_uid=os.getuid())

    assert snapshot.parser == "opaque"
    assert snapshot.opaque is True
    assert snapshot.error_type == "InvalidTranscript"
    assert snapshot.content is None
    assert snapshot.source_bytes == len(raw)
    assert snapshot.source_sha256 == hashlib.sha256(raw).hexdigest()
    assert b"SENSITIVE-MALFORMED-SENTINEL" not in snapshot.model_dump_json().encode()


def test_oversized_transcript_is_not_parsed(tmp_path: Path) -> None:
    path = tmp_path / "large.json"
    raw = b'{"text":"' + b"x" * 100 + b'"}'
    path.write_bytes(raw)

    snapshot = snapshot_transcript(path, expected_uid=os.getuid(), max_source_bytes=32)

    assert snapshot.parser == "opaque"
    assert snapshot.opaque is True
    assert snapshot.error_type == "SourceTooLarge"
    assert snapshot.content is None
    assert snapshot.source_bytes == len(raw)
    assert snapshot.source_sha256 == hashlib.sha256(raw).hexdigest()


def test_snapshot_rejects_symlink_and_unexpected_owner(tmp_path: Path) -> None:
    path = tmp_path / "transcript.json"
    path.write_text("{}")
    link = tmp_path / "linked.json"
    link.symlink_to(path)

    with pytest.raises(ArchiveSecurityError, match="regular file"):
        snapshot_transcript(link, expected_uid=os.getuid())
    with pytest.raises(ArchiveSecurityError, match="owner"):
        snapshot_transcript(path, expected_uid=os.getuid() + 1)


def test_binary_transcript_is_opaque_and_never_echoed(tmp_path: Path) -> None:
    path = tmp_path / "transcript.bin"
    raw = b"\x89PNG\r\n\x1a\nSENSITIVE-BINARY-SENTINEL"
    path.write_bytes(raw)

    snapshot = snapshot_transcript(path, expected_uid=os.getuid())

    assert snapshot.opaque is True
    assert snapshot.error_type == "InvalidEncoding"
    assert snapshot.source_sha256 == hashlib.sha256(raw).hexdigest()
    assert "SENSITIVE-BINARY-SENTINEL" not in snapshot.model_dump_json()
