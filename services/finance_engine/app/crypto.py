from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field
from datetime import date
from typing import cast
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

AES_256_KEY_BYTES = 32
GCM_NONCE_BYTES = 12


def _require_master_key(master_key: bytes) -> None:
    if len(master_key) != AES_256_KEY_BYTES:
        raise ValueError("master key must contain exactly 32 bytes")


def _wrap_context(version: int) -> bytes:
    if version < 1:
        raise ValueError("key version must be positive")
    return f"fbm:finance:dek:v{version}".encode()


@dataclass(frozen=True, slots=True)
class AeadContext:
    purpose: str
    record_id: UUID
    product_id: UUID
    period: date

    def associated_data(self) -> bytes:
        if not self.purpose or len(self.purpose) > 100:
            raise ValueError("invalid encryption purpose")
        return json.dumps(
            {
                "period": self.period.isoformat(),
                "product_id": str(self.product_id),
                "purpose": self.purpose,
                "record_id": str(self.record_id),
            },
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode()


@dataclass(frozen=True, slots=True)
class EnvelopeKey:
    version: int
    wrap_nonce: bytes = field(repr=False)
    wrapped_data_key: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class EncryptedRecord:
    key_version: int
    nonce: bytes = field(repr=False)
    ciphertext: bytes = field(repr=False)


def create_envelope_key(master_key: bytes, *, version: int) -> EnvelopeKey:
    _require_master_key(master_key)
    data_key = secrets.token_bytes(AES_256_KEY_BYTES)
    nonce = secrets.token_bytes(GCM_NONCE_BYTES)
    wrapped = AESGCM(master_key).encrypt(nonce, data_key, _wrap_context(version))
    return EnvelopeKey(version=version, wrap_nonce=nonce, wrapped_data_key=wrapped)


class EnvelopeCipher:
    def __init__(
        self,
        master_key: bytes,
        envelopes: dict[int, EnvelopeKey],
        *,
        active_version: int,
    ) -> None:
        _require_master_key(master_key)
        if active_version not in envelopes:
            raise ValueError("active key version is unavailable")
        self._master_key = master_key
        self._envelopes = dict(envelopes)
        self._active_version = active_version
        self._unwrapped: dict[int, bytes] = {}

    def __repr__(self) -> str:
        versions = sorted(self._envelopes)
        return f"EnvelopeCipher(active_version={self._active_version}, versions={versions})"

    def _data_key(self, version: int) -> bytes:
        if version in self._unwrapped:
            return self._unwrapped[version]
        try:
            envelope = self._envelopes[version]
        except KeyError as exc:
            raise ValueError("encrypted record uses an unavailable key version") from exc
        data_key = AESGCM(self._master_key).decrypt(
            envelope.wrap_nonce,
            envelope.wrapped_data_key,
            _wrap_context(envelope.version),
        )
        if len(data_key) != AES_256_KEY_BYTES:
            raise ValueError("unwrapped data key has an invalid length")
        self._unwrapped[version] = data_key
        return data_key

    def encrypt_json(self, payload: dict[str, object], context: AeadContext) -> EncryptedRecord:
        plaintext = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode()
        nonce = secrets.token_bytes(GCM_NONCE_BYTES)
        ciphertext = AESGCM(self._data_key(self._active_version)).encrypt(
            nonce,
            plaintext,
            context.associated_data(),
        )
        return EncryptedRecord(
            key_version=self._active_version,
            nonce=nonce,
            ciphertext=ciphertext,
        )

    def decrypt_json(self, record: EncryptedRecord, context: AeadContext) -> dict[str, object]:
        plaintext = AESGCM(self._data_key(record.key_version)).decrypt(
            record.nonce,
            record.ciphertext,
            context.associated_data(),
        )
        value = json.loads(plaintext)
        if not isinstance(value, dict):
            raise ValueError("encrypted payload must contain a JSON object")
        return cast(dict[str, object], value)
