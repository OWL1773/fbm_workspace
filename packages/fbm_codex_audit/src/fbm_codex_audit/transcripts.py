"""Bounded, owner-checked snapshots of unstable Codex transcript files."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import stat
from collections.abc import Mapping
from pathlib import Path

from fbm_codex_audit.errors import ArchiveSecurityError
from fbm_codex_audit.models import TranscriptSnapshot
from fbm_codex_audit.redaction import RedactionPolicy, sanitize_value

_READ_CHUNK_BYTES = 64 * 1024
_BINARY_CONTENT_TYPES = frozenset({"image", "audio", "binary", "file"})


def _open_verified(path: Path, *, expected_uid: int) -> int:
    try:
        initial = path.lstat()
    except OSError as exc:
        raise ArchiveSecurityError(f"unavailable transcript path: {path}") from exc
    if path.is_symlink() or not stat.S_ISREG(initial.st_mode):
        raise ArchiveSecurityError(f"transcript path is not a regular file: {path}")
    if initial.st_uid != expected_uid:
        raise ArchiveSecurityError(f"unexpected transcript owner: {path}")
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise ArchiveSecurityError(f"cannot open transcript path: {path}") from exc
    opened = os.fstat(descriptor)
    if (
        not stat.S_ISREG(opened.st_mode)
        or opened.st_uid != expected_uid
        or opened.st_dev != initial.st_dev
        or opened.st_ino != initial.st_ino
    ):
        os.close(descriptor)
        raise ArchiveSecurityError(f"transcript path changed during open: {path}")
    return descriptor


def _read_and_digest(
    descriptor: int, *, max_source_bytes: int
) -> tuple[bytes | None, int, str]:
    digest = hashlib.sha256()
    buffered = bytearray()
    source_bytes = 0
    while True:
        chunk = os.read(descriptor, _READ_CHUNK_BYTES)
        if not chunk:
            break
        digest.update(chunk)
        source_bytes += len(chunk)
        if source_bytes <= max_source_bytes:
            buffered.extend(chunk)
        else:
            buffered.clear()
    content = bytes(buffered) if source_bytes <= max_source_bytes else None
    return content, source_bytes, digest.hexdigest()


def _decode_binary_blocks(value: object) -> object:
    if isinstance(value, Mapping):
        mime_type = value.get("mime_type")
        encoded = value.get("data")
        content_type = value.get("type")
        if (
            isinstance(mime_type, str)
            and isinstance(encoded, str)
            and content_type in _BINARY_CONTENT_TYPES
        ):
            try:
                binary = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError):
                encoded_bytes = encoded.encode("utf-8")
                evidence = {
                    str(key): _decode_binary_blocks(item)
                    for key, item in value.items()
                    if key != "data"
                }
                evidence["binary_encoding"] = "invalid-base64"
                evidence["encoded_bytes"] = len(encoded_bytes)
                evidence["sha256"] = hashlib.sha256(encoded_bytes).hexdigest()
                return evidence
            else:
                evidence = {
                    str(key): _decode_binary_blocks(item)
                    for key, item in value.items()
                    if key != "data"
                }
                evidence["binary_bytes"] = len(binary)
                evidence["sha256"] = hashlib.sha256(binary).hexdigest()
                return evidence
        return {str(key): _decode_binary_blocks(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_decode_binary_blocks(item) for item in value]
    return value


def _contains_truncation(value: object) -> bool:
    if isinstance(value, Mapping):
        if value.get("truncated") is True:
            return True
        return any(_contains_truncation(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_truncation(item) for item in value)
    return False


def _opaque_snapshot(
    *, source_bytes: int, source_sha256: str, error_type: str
) -> TranscriptSnapshot:
    return TranscriptSnapshot(
        parser="opaque",
        source_bytes=source_bytes,
        source_sha256=source_sha256,
        content=None,
        opaque=True,
        error_type=error_type,
    )


def snapshot_transcript(
    path: Path,
    *,
    expected_uid: int,
    policy: RedactionPolicy | None = None,
    max_source_bytes: int = 8 * 1024 * 1024,
) -> TranscriptSnapshot:
    """Read one transcript without following links or retaining unbounded content."""

    if expected_uid < 0:
        raise ValueError("expected_uid must be non-negative")
    if max_source_bytes < 1:
        raise ValueError("max_source_bytes must be positive")
    descriptor = _open_verified(path, expected_uid=expected_uid)
    try:
        raw, source_bytes, source_sha256 = _read_and_digest(
            descriptor,
            max_source_bytes=max_source_bytes,
        )
    finally:
        os.close(descriptor)
    if raw is None:
        return _opaque_snapshot(
            source_bytes=source_bytes,
            source_sha256=source_sha256,
            error_type="SourceTooLarge",
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return _opaque_snapshot(
            source_bytes=source_bytes,
            source_sha256=source_sha256,
            error_type="InvalidEncoding",
        )
    parser = "json"
    try:
        parsed: object = json.loads(text)
    except json.JSONDecodeError:
        parser = "jsonl"
        try:
            parsed = [json.loads(line) for line in text.splitlines() if line.strip()]
            if not parsed:
                raise ValueError("empty transcript")
        except (json.JSONDecodeError, ValueError):
            return _opaque_snapshot(
                source_bytes=source_bytes,
                source_sha256=source_sha256,
                error_type="InvalidTranscript",
            )
    sanitized = sanitize_value(
        _decode_binary_blocks(parsed),
        policy=policy or RedactionPolicy(),
    )
    return TranscriptSnapshot(
        parser=parser,
        source_bytes=source_bytes,
        source_sha256=source_sha256,
        content=sanitized,
        truncated=_contains_truncation(sanitized),
    )
