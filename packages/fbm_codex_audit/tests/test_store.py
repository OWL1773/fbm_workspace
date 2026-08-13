from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fbm_codex_audit.canonical import canonical_json_bytes
from fbm_codex_audit.checkpoints import public_key_fingerprint, verify_checkpoint
from fbm_codex_audit.models import HookEvent
from fbm_codex_audit.store import ArchiveSecurityError, SegmentedEventStore


def _event(session_id: str = "session-1", prompt: str = "Вопрос") -> HookEvent:
    return HookEvent(
        event_name="UserPromptSubmit",
        session_id=session_id,
        cwd="/srv/fbm/project",
        payload={"prompt": prompt},
        payload_bytes=len(prompt.encode()),
    )


def _segment_paths(root: Path) -> list[Path]:
    return sorted(root.glob("events-*.jsonl"))


def _write_checkpoint_keys(root: Path) -> tuple[Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    private_key = Ed25519PrivateKey.generate()
    private_path = root / "checkpoint-private.pem"
    public_path = root / "checkpoint-public.pem"
    private_path.write_bytes(
        private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    public_path.write_bytes(
        private_key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    private_path.chmod(0o600)
    public_path.chmod(0o644)
    return private_path, public_path


def test_append_writes_one_durable_hash_linked_record(tmp_path: Path) -> None:
    root = tmp_path / "archive"
    store = SegmentedEventStore(root)

    receipt = store.append(
        _event(),
        actor="reader-one",
        peer_uid=22001,
        received_at=datetime(2026, 8, 13, 12, tzinfo=UTC),
    )

    segment = _segment_paths(root)[0]
    raw = segment.read_bytes()
    assert raw.endswith(b"\n")
    assert raw.count(b"\n") == 1
    record = json.loads(raw)
    event_hash = record.pop("event_hash")
    assert record["sequence"] == 1
    assert record["previous_hash"] is None
    assert event_hash == hashlib.sha256(canonical_json_bytes(record)).hexdigest()
    assert receipt.sequence == 1
    assert receipt.event_hash == event_hash
    assert store.verify().valid


def test_reopen_continues_sequence_and_rotation_links_segments(tmp_path: Path) -> None:
    root = tmp_path / "archive"
    first = SegmentedEventStore(root).append(
        _event("session-1"),
        actor="reader-one",
        peer_uid=22001,
        received_at=datetime(2026, 8, 13, 23, 59, tzinfo=UTC),
    )
    second = SegmentedEventStore(root).append(
        _event("session-2"),
        actor="reader-one",
        peer_uid=22001,
        received_at=datetime(2026, 8, 14, 0, 1, tzinfo=UTC),
    )

    paths = _segment_paths(root)
    assert len(paths) == 2
    second_record = json.loads(paths[1].read_text().splitlines()[0])
    assert second.sequence == 2
    assert second_record["previous_hash"] == first.event_hash
    assert SegmentedEventStore(root).verify().valid


@pytest.mark.parametrize(
    "mutation", ["payload", "partial", "delete", "duplicate_sequence", "invalid_json"]
)
def test_verify_detects_tamper_partial_write_and_deletion(tmp_path: Path, mutation: str) -> None:
    root = tmp_path / "archive"
    store = SegmentedEventStore(root)
    store.append(_event("one"), actor="reader", peer_uid=22001)
    store.append(_event("two"), actor="reader", peer_uid=22001)
    segment = _segment_paths(root)[0]
    lines = segment.read_text().splitlines()
    if mutation == "payload":
        lines[0] = lines[0].replace("Вопрос", "Подмена")
        segment.write_text("\n".join(lines) + "\n")
    elif mutation == "partial":
        segment.write_bytes(segment.read_bytes() + b'{"sequence":')
    elif mutation == "delete":
        segment.write_text(lines[0] + "\n")
    elif mutation == "duplicate_sequence":
        lines[1] = lines[1].replace('"sequence":2', '"sequence":1')
        segment.write_text("\n".join(lines) + "\n")
    else:
        segment.write_text("{not-json}\n" + lines[1] + "\n")

    result = SegmentedEventStore(root).verify()

    assert not result.valid
    assert result.reason is not None


def test_append_returns_no_receipt_when_segment_fsync_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "archive"
    store = SegmentedEventStore(root)

    def fail_fsync(_descriptor: int) -> None:
        raise OSError("synthetic fsync failure")

    monkeypatch.setattr(os, "fsync", fail_fsync)
    with pytest.raises(OSError, match="synthetic fsync failure"):
        store.append(_event(), actor="reader", peer_uid=22001)

    assert not (root / "state.json").exists()


def test_store_rejects_symlink_root_and_segment(tmp_path: Path) -> None:
    real_root = tmp_path / "real"
    real_root.mkdir(mode=0o700)
    linked_root = tmp_path / "linked"
    linked_root.symlink_to(real_root, target_is_directory=True)

    with pytest.raises(ArchiveSecurityError):
        SegmentedEventStore(linked_root)

    store = SegmentedEventStore(real_root)
    store.append(_event(), actor="reader", peer_uid=22001)
    segment = _segment_paths(real_root)[0]
    evidence = tmp_path / "evidence"
    evidence.write_text(segment.read_text())
    segment.unlink()
    segment.symlink_to(evidence)
    with pytest.raises(ArchiveSecurityError):
        SegmentedEventStore(real_root).verify()


def test_privileged_mode_rejects_group_writable_archive(tmp_path: Path) -> None:
    root = tmp_path / "archive"
    root.mkdir(mode=0o770)
    root.chmod(0o770)

    with pytest.raises(ArchiveSecurityError):
        SegmentedEventStore(root, require_secure_permissions=True)


def test_store_never_deletes_old_segments(tmp_path: Path) -> None:
    root = tmp_path / "archive"
    store = SegmentedEventStore(root)
    for day in range(1, 6):
        store.append(
            _event(f"session-{day}"),
            actor="reader",
            peer_uid=22001,
            received_at=datetime(2026, 8, day, tzinfo=UTC),
        )

    assert len(_segment_paths(root)) == 5


def test_sealed_checkpoint_signature_detects_wrong_key_and_tamper(tmp_path: Path) -> None:
    root = tmp_path / "archive"
    private_path, public_path = _write_checkpoint_keys(tmp_path)
    store = SegmentedEventStore(root)
    store.append(_event(), actor="reader", peer_uid=22001)

    receipt = store.seal_checkpoint(private_key_path=private_path)

    fingerprint = public_key_fingerprint(public_path)
    assert verify_checkpoint(
        receipt.checkpoint_path,
        public_key_path=public_path,
        expected_fingerprint=fingerprint,
    )
    wrong_private, wrong_public = _write_checkpoint_keys(tmp_path / "wrong")
    assert wrong_private.exists()
    with pytest.raises(ArchiveSecurityError):
        verify_checkpoint(receipt.checkpoint_path, public_key_path=wrong_public)
    checkpoint = json.loads(receipt.checkpoint_path.read_text())
    checkpoint["payload"]["sequence"] = 999
    receipt.checkpoint_path.write_text(json.dumps(checkpoint))
    with pytest.raises(ArchiveSecurityError):
        verify_checkpoint(receipt.checkpoint_path, public_key_path=public_path)


def test_checkpoint_rejects_unexpected_public_key_fingerprint(tmp_path: Path) -> None:
    private_path, public_path = _write_checkpoint_keys(tmp_path)
    root = tmp_path / "archive"
    store = SegmentedEventStore(root)
    store.append(_event(), actor="reader", peer_uid=22001)
    receipt = store.seal_checkpoint(private_key_path=private_path)

    with pytest.raises(ArchiveSecurityError):
        verify_checkpoint(
            receipt.checkpoint_path,
            public_key_path=public_path,
            expected_fingerprint="sha256:" + "0" * 64,
        )


def test_store_rejects_non_regular_archive_state(tmp_path: Path) -> None:
    root = tmp_path / "archive"
    store = SegmentedEventStore(root)
    store.append(_event(), actor="reader", peer_uid=22001)
    state = root / "state.json"
    state.unlink()
    state.mkdir()

    with pytest.raises(ArchiveSecurityError):
        SegmentedEventStore(root).verify()


def test_checkpoint_key_file_must_not_be_group_writable(tmp_path: Path) -> None:
    private_path, _ = _write_checkpoint_keys(tmp_path)
    private_path.chmod(0o660)
    root = tmp_path / "archive"
    store = SegmentedEventStore(root)
    store.append(_event(), actor="reader", peer_uid=22001)

    with pytest.raises(ArchiveSecurityError):
        store.seal_checkpoint(private_key_path=private_path)


def test_archive_files_are_owner_only(tmp_path: Path) -> None:
    root = tmp_path / "archive"
    store = SegmentedEventStore(root)
    store.append(_event(), actor="reader", peer_uid=22001)

    assert os.stat(root).st_mode & 0o777 == 0o700
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in root.iterdir())
