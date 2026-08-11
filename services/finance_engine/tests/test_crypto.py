from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
from app.crypto import (
    AeadContext,
    EnvelopeCipher,
    create_envelope_key,
)
from cryptography.exceptions import InvalidTag


def _context() -> AeadContext:
    return AeadContext(
        purpose="private-cost-snapshot",
        record_id=uuid4(),
        product_id=uuid4(),
        period=date(2026, 7, 1),
    )


def test_aead_uses_unique_nonce_and_binds_ciphertext_to_context() -> None:
    master_key = bytes(range(32))
    envelope = create_envelope_key(master_key, version=1)
    cipher = EnvelopeCipher(master_key, {1: envelope}, active_version=1)
    context = _context()
    payload = {"labor_total": "350000.00", "resource_total": "70000.00"}

    first = cipher.encrypt_json(payload, context)
    second = cipher.encrypt_json(payload, context)

    assert first.nonce != second.nonce
    assert first.ciphertext != second.ciphertext
    assert cipher.decrypt_json(first, context) == payload
    with pytest.raises(InvalidTag):
        cipher.decrypt_json(
            first,
            AeadContext(
                purpose=context.purpose,
                record_id=context.record_id,
                product_id=uuid4(),
                period=context.period,
            ),
        )


def test_wrong_master_key_cannot_unwrap_data_key() -> None:
    master_key = bytes(range(32))
    envelope = create_envelope_key(master_key, version=1)
    context = _context()
    record = EnvelopeCipher(master_key, {1: envelope}, active_version=1).encrypt_json(
        {"exact_total": "420000.00"}, context
    )

    wrong = EnvelopeCipher(bytes(reversed(range(32))), {1: envelope}, active_version=1)

    with pytest.raises(InvalidTag):
        wrong.decrypt_json(record, context)


def test_key_versions_decrypt_old_records_without_exposing_key_or_plaintext() -> None:
    master_key = bytes(range(32))
    first_key = create_envelope_key(master_key, version=1)
    first_cipher = EnvelopeCipher(master_key, {1: first_key}, active_version=1)
    context = _context()
    old_record = first_cipher.encrypt_json({"private_canary": "SALARY-CANARY"}, context)
    second_key = create_envelope_key(master_key, version=2)
    rotated = EnvelopeCipher(
        master_key,
        {1: first_key, 2: second_key},
        active_version=2,
    )

    new_record = rotated.encrypt_json({"exact_total": "500000.00"}, context)

    assert old_record.key_version == 1
    assert new_record.key_version == 2
    assert rotated.decrypt_json(old_record, context)["private_canary"] == "SALARY-CANARY"
    combined_repr = repr(first_key) + repr(second_key) + repr(old_record) + repr(rotated)
    assert "SALARY-CANARY" not in combined_repr
    assert master_key.hex() not in combined_repr
