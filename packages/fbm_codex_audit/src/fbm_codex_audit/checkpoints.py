"""Ed25519-signed archive checkpoint helpers."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from fbm_codex_audit.canonical import canonical_json_bytes
from fbm_codex_audit.errors import ArchiveSecurityError


@dataclass(frozen=True, slots=True)
class CheckpointReceipt:
    checkpoint_path: Path
    sealed_paths: tuple[Path, ...]
    sequence: int
    tail_hash: str


def _read_regular(path: Path, *, private: bool = False) -> bytes:
    try:
        info = path.lstat()
    except OSError as exc:
        raise ArchiveSecurityError(f"unavailable key path: {path}") from exc
    if not stat.S_ISREG(info.st_mode) or path.is_symlink():
        raise ArchiveSecurityError(f"key path is not a regular file: {path}")
    if info.st_mode & 0o022:
        raise ArchiveSecurityError(f"key path is writable by group/other: {path}")
    if private and info.st_mode & 0o077:
        raise ArchiveSecurityError(f"private key permissions are not owner-only: {path}")
    return path.read_bytes()


def _public_der(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def public_key_fingerprint(path: Path) -> str:
    raw = _read_regular(path)
    try:
        key = serialization.load_pem_public_key(raw)
    except (TypeError, ValueError) as exc:
        raise ArchiveSecurityError(f"invalid public key: {path}") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise ArchiveSecurityError(f"public key is not Ed25519: {path}")
    return "sha256:" + hashlib.sha256(_public_der(key)).hexdigest()


def sign_checkpoint(payload: dict[str, object], *, private_key_path: Path) -> dict[str, object]:
    raw = _read_regular(private_key_path, private=True)
    try:
        key = serialization.load_pem_private_key(raw, password=None)
    except (TypeError, ValueError) as exc:
        raise ArchiveSecurityError(f"invalid private key: {private_key_path}") from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise ArchiveSecurityError(f"private key is not Ed25519: {private_key_path}")
    signature = key.sign(canonical_json_bytes(payload))
    fingerprint = "sha256:" + hashlib.sha256(_public_der(key.public_key())).hexdigest()
    return {
        "algorithm": "Ed25519",
        "public_key_fingerprint": fingerprint,
        "payload": payload,
        "signature": base64.b64encode(signature).decode("ascii"),
    }


def verify_checkpoint(
    checkpoint_path: Path,
    *,
    public_key_path: Path,
    expected_fingerprint: str | None = None,
) -> bool:
    raw_checkpoint = _read_regular(checkpoint_path)
    try:
        document = json.loads(raw_checkpoint)
        payload = document["payload"]
        signature = base64.b64decode(document["signature"], validate=True)
        fingerprint = document["public_key_fingerprint"]
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ArchiveSecurityError(f"invalid checkpoint envelope: {checkpoint_path}") from exc
    if document.get("algorithm") != "Ed25519" or not isinstance(payload, dict):
        raise ArchiveSecurityError(f"invalid checkpoint algorithm/payload: {checkpoint_path}")
    actual_fingerprint = public_key_fingerprint(public_key_path)
    if fingerprint != actual_fingerprint:
        raise ArchiveSecurityError(f"checkpoint key mismatch: {checkpoint_path}")
    if expected_fingerprint is not None and actual_fingerprint != expected_fingerprint:
        raise ArchiveSecurityError(f"unexpected checkpoint key fingerprint: {checkpoint_path}")
    try:
        public_key = serialization.load_pem_public_key(_read_regular(public_key_path))
        if not isinstance(public_key, Ed25519PublicKey):
            raise ArchiveSecurityError(f"public key is not Ed25519: {public_key_path}")
        public_key.verify(signature, canonical_json_bytes(payload))
    except InvalidSignature as exc:
        raise ArchiveSecurityError(f"invalid checkpoint signature: {checkpoint_path}") from exc
    return True


def write_signed_checkpoint(
    path: Path,
    payload: dict[str, object],
    *,
    private_key_path: Path,
) -> None:
    document = sign_checkpoint(payload, private_key_path=private_key_path)
    data = canonical_json_bytes(document) + b"\n"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags, 0o600)
    except OSError as exc:
        raise ArchiveSecurityError(f"cannot create checkpoint: {path}") from exc
    try:
        offset = 0
        while offset < len(data):
            written = os.write(descriptor, data[offset:])
            if written <= 0:
                raise OSError("short checkpoint write")
            offset += written
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
