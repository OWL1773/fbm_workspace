"""Process-safe append-only JSONL archive with a global SHA-256 chain."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TypedDict

from fbm_codex_audit.canonical import canonical_json_bytes
from fbm_codex_audit.checkpoints import CheckpointReceipt, sign_checkpoint, write_signed_checkpoint
from fbm_codex_audit.errors import ArchiveIntegrityError, ArchiveSecurityError
from fbm_codex_audit.models import CollectorReceipt, HookEvent, StoredEvent, VerificationResult
from fbm_codex_audit.redaction import RedactionPolicy, sanitize_mapping

__all__ = ["ArchiveIntegrityError", "ArchiveSecurityError", "SegmentedEventStore"]


class _ArchiveState(TypedDict):
    schema_version: int
    last_sequence: int
    last_hash: str
    current_segment: str | None
    current_date: str | None
    segment_counter: int


class SegmentedEventStore:
    """Append events durably while refusing unexpected filesystem objects."""

    def __init__(
        self,
        root: Path,
        *,
        require_secure_permissions: bool = False,
        redaction_policy: RedactionPolicy | None = None,
    ) -> None:
        self.root = root
        self.require_secure_permissions = require_secure_permissions
        self.redaction_policy = redaction_policy or RedactionPolicy()
        self._prepare_root()

    @property
    def _state_path(self) -> Path:
        return self.root / "state.json"

    @property
    def _lock_path(self) -> Path:
        return self.root / ".append.lock"

    def _prepare_root(self) -> None:
        try:
            self.root.mkdir(parents=True, mode=0o700)
        except FileExistsError:
            pass
        try:
            info = self.root.lstat()
        except OSError as exc:
            raise ArchiveSecurityError(f"unavailable archive root: {self.root}") from exc
        if self.root.is_symlink() or not stat.S_ISDIR(info.st_mode):
            raise ArchiveSecurityError(f"archive root is not a real directory: {self.root}")
        if self.require_secure_permissions and info.st_mode & 0o077:
            raise ArchiveSecurityError(f"archive root permissions are too broad: {self.root}")

    @staticmethod
    def _assert_regular(path: Path) -> None:
        try:
            info = path.lstat()
        except FileNotFoundError:
            return
        if path.is_symlink() or not stat.S_ISREG(info.st_mode):
            raise ArchiveSecurityError(f"archive path is not a regular file: {path}")
        if info.st_mode & 0o022:
            raise ArchiveSecurityError(f"archive path is writable by group/other: {path}")

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self._assert_regular(self._lock_path)
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(self._lock_path, flags, 0o600)
        try:
            os.fchmod(descriptor, 0o600)
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def _read_state(self) -> _ArchiveState | None:
        self._assert_regular(self._state_path)
        if not self._state_path.exists():
            return None
        try:
            state = json.loads(self._state_path.read_bytes())
        except (OSError, json.JSONDecodeError) as exc:
            raise ArchiveSecurityError(f"invalid archive state: {self._state_path}") from exc
        if not isinstance(state, dict):
            raise ArchiveSecurityError(f"invalid archive state shape: {self._state_path}")
        if (
            state.get("schema_version") != 1
            or not isinstance(state.get("last_sequence"), int)
            or isinstance(state.get("last_sequence"), bool)
            or not isinstance(state.get("last_hash"), str)
            or not isinstance(state.get("segment_counter"), int)
            or isinstance(state.get("segment_counter"), bool)
            or not isinstance(state.get("current_segment"), (str, type(None)))
            or not isinstance(state.get("current_date"), (str, type(None)))
        ):
            raise ArchiveSecurityError(f"invalid archive state fields: {self._state_path}")
        return _ArchiveState(
            schema_version=1,
            last_sequence=state["last_sequence"],
            last_hash=state["last_hash"],
            current_segment=state["current_segment"],
            current_date=state["current_date"],
            segment_counter=state["segment_counter"],
        )

    def _write_state(self, state: _ArchiveState) -> None:
        temporary = self.root / f".state-{os.getpid()}-{uuid.uuid4().hex}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(temporary, flags, 0o600)
        try:
            data = canonical_json_bytes(state) + b"\n"
            self._write_all(descriptor, data)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.replace(temporary, self._state_path)
        self._fsync_root()

    def _fsync_root(self) -> None:
        descriptor = os.open(self.root, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    @staticmethod
    def _write_all(descriptor: int, data: bytes) -> None:
        offset = 0
        while offset < len(data):
            written = os.write(descriptor, data[offset:])
            if written <= 0:
                raise OSError("short archive write")
            offset += written

    def _segment_paths(self) -> list[Path]:
        paths = sorted(self.root.glob("events-*.jsonl"))
        for path in paths:
            self._assert_regular(path)
        return paths

    def _next_segment(
        self, state: _ArchiveState | None, received_at: datetime
    ) -> tuple[Path, int]:
        date_text = received_at.date().isoformat()
        if state is not None:
            current = state["current_segment"]
            current_date = state["current_date"]
            counter = state["segment_counter"]
            if isinstance(current, str) and current and current_date == date_text:
                return self.root / current, counter
            next_counter = counter + 1
        else:
            next_counter = 1
        name = f"events-{date_text}-{next_counter:06d}.jsonl"
        return self.root / name, next_counter

    def append(
        self,
        event: HookEvent,
        *,
        actor: str,
        peer_uid: int,
        received_at: datetime | None = None,
    ) -> CollectorReceipt:
        timestamp = (received_at or datetime.now(UTC)).astimezone(UTC)
        sanitized_event = event.model_copy(
            update={"payload": sanitize_mapping(event.payload, policy=self.redaction_policy)}
        )
        with self._locked():
            verification = self._verify_unlocked()
            if not verification.valid:
                raise ArchiveIntegrityError(
                    f"archive verification failed at sequence "
                    f"{verification.first_invalid_sequence or 0}"
                )
            state = self._read_state()
            last_sequence = state["last_sequence"] if state is not None else 0
            previous_hash = str(state["last_hash"]) if state is not None else None
            segment_path, counter = self._next_segment(state, timestamp)
            self._assert_regular(segment_path)
            record: dict[str, object] = {
                "schema_version": 1,
                "sequence": last_sequence + 1,
                "received_at": timestamp,
                "actor": actor,
                "peer_uid": peer_uid,
                "event": sanitized_event,
                "previous_hash": previous_hash,
            }
            event_hash = hashlib.sha256(canonical_json_bytes(record)).hexdigest()
            complete = {**record, "event_hash": event_hash}
            StoredEvent.model_validate(complete)
            flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            descriptor = os.open(segment_path, flags, 0o600)
            try:
                os.fchmod(descriptor, 0o600)
                self._write_all(descriptor, canonical_json_bytes(complete) + b"\n")
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            self._write_state(
                {
                    "schema_version": 1,
                    "last_sequence": last_sequence + 1,
                    "last_hash": event_hash,
                    "current_segment": segment_path.name,
                    "current_date": timestamp.date().isoformat(),
                    "segment_counter": counter,
                }
            )
            return CollectorReceipt(sequence=last_sequence + 1, event_hash=event_hash)

    def verify(self) -> VerificationResult:
        with self._locked():
            return self._verify_unlocked()

    def _verify_unlocked(self) -> VerificationResult:
        state = self._read_state()
        expected_sequence = 1
        previous_hash: str | None = None
        checked = 0
        for path in self._segment_paths():
            try:
                raw = path.read_bytes()
            except OSError as exc:
                raise ArchiveSecurityError(f"cannot read archive segment: {path}") from exc
            if raw and not raw.endswith(b"\n"):
                return VerificationResult(
                    valid=False,
                    checked_events=checked,
                    first_invalid_sequence=expected_sequence,
                    first_invalid_path=str(path),
                    reason="partial final line",
                )
            for line in raw.splitlines():
                try:
                    value = json.loads(line)
                    stored = StoredEvent.model_validate(value)
                except (json.JSONDecodeError, ValueError):
                    return VerificationResult(
                        valid=False,
                        checked_events=checked,
                        first_invalid_sequence=expected_sequence,
                        first_invalid_path=str(path),
                        reason="invalid event record",
                    )
                without_hash = dict(value)
                without_hash.pop("event_hash", None)
                calculated = hashlib.sha256(canonical_json_bytes(without_hash)).hexdigest()
                if (
                    stored.sequence != expected_sequence
                    or stored.previous_hash != previous_hash
                    or stored.event_hash != calculated
                ):
                    return VerificationResult(
                        valid=False,
                        checked_events=checked,
                        first_invalid_sequence=expected_sequence,
                        first_invalid_path=str(path),
                        reason="hash/sequence link mismatch",
                    )
                checked += 1
                expected_sequence += 1
                previous_hash = stored.event_hash
        if checked == 0:
            if state is not None:
                return VerificationResult(
                    valid=False,
                    checked_events=0,
                    first_invalid_sequence=1,
                    first_invalid_path=str(self._state_path),
                    reason="state exists without events",
                )
            return VerificationResult(valid=True, checked_events=0)
        if state is None:
            return VerificationResult(
                valid=False,
                checked_events=checked,
                first_invalid_sequence=expected_sequence,
                first_invalid_path=str(self._state_path),
                reason="missing durable state",
            )
        if state.get("last_sequence") != checked or state.get("last_hash") != previous_hash:
            return VerificationResult(
                valid=False,
                checked_events=checked,
                first_invalid_sequence=expected_sequence,
                first_invalid_path=str(self._state_path),
                reason="durable state tail mismatch",
            )
        return VerificationResult(valid=True, checked_events=checked)

    def seal_checkpoint(self, *, private_key_path: Path) -> CheckpointReceipt:
        with self._locked():
            result = self._verify_unlocked()
            if not result.valid or result.checked_events == 0:
                raise ArchiveIntegrityError("cannot seal an empty or invalid archive")
            state = self._read_state()
            if state is None:
                raise ArchiveIntegrityError("cannot seal archive without durable state")
            segment_entries: list[dict[str, object]] = []
            segment_paths = self._segment_paths()
            for path in segment_paths:
                raw = path.read_bytes()
                segment_entries.append(
                    {
                        "name": path.name,
                        "bytes": len(raw),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                    }
                )
            signed = sign_checkpoint(
                {"probe": True},
                private_key_path=private_key_path,
            )
            payload: dict[str, object] = {
                "schema_version": 1,
                "created_at": datetime.now(UTC),
                "sequence": state["last_sequence"],
                "tail_hash": state["last_hash"],
                "segments": segment_entries,
                "public_key_fingerprint": signed["public_key_fingerprint"],
            }
            checkpoint_path = self.root / f"checkpoint-{state['last_sequence']:012d}.json"
            write_signed_checkpoint(
                checkpoint_path,
                payload,
                private_key_path=private_key_path,
            )
            self._fsync_root()
            next_state = _ArchiveState(
                schema_version=state["schema_version"],
                last_sequence=state["last_sequence"],
                last_hash=state["last_hash"],
                current_segment=None,
                current_date=None,
                segment_counter=state["segment_counter"],
            )
            self._write_state(next_state)
            return CheckpointReceipt(
                checkpoint_path=checkpoint_path,
                sealed_paths=tuple(segment_paths),
                sequence=state["last_sequence"],
                tail_hash=str(state["last_hash"]),
            )
