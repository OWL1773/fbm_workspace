from __future__ import annotations

import hashlib

import pytest
from fbm_codex_audit.redaction import (
    RedactionPolicy,
    sanitize_mapping,
    sanitize_text,
    sanitize_value,
)
from fbm_common.redaction import REDACTED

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


@pytest.mark.parametrize(
    ("source", "placeholder"),
    [
        (
            "Authorization: Bearer sk-test-SYNTHETIC-123456789",
            "[REDACTED:BEARER_TOKEN]",
        ),
        ("Cookie: session=synthetic-cookie-value", "[REDACTED:COOKIE]"),
        ("password=SyntheticPassword123!", "[REDACTED:PASSWORD]"),
        ("access_token=synthetic-access-token", "[REDACTED:ACCESS_TOKEN]"),
        ("refresh_token=synthetic-refresh-token", "[REDACTED:REFRESH_TOKEN]"),
        (
            "postgresql://reader:synthetic-database-password@db.invalid/fbm",
            "[REDACTED:URI_CREDENTIALS]",
        ),
        ("totp_secret=JBSWY3DPEHPK3PXP", "[REDACTED:TOTP_SECRET]"),
        ("recovery_code=ABCD-EFGH-IJKL", "[REDACTED:RECOVERY_CODE]"),
        ("finance_key=synthetic-finance-key", "[REDACTED:FINANCE_KEY]"),
        (
            "-----BEGIN PRIVATE KEY-----\nSYNTHETIC_PRIVATE_KEY_BODY\n-----END PRIVATE KEY-----",
            "[REDACTED:PRIVATE_KEY]",
        ),
        (
            "Персональная ставка сотрудника — 5000 руб.",
            "[REDACTED:PERSONAL_COMPENSATION]",
        ),
        ("Employee salary is 100000", "[REDACTED:PERSONAL_COMPENSATION]"),
    ],
)
def test_sanitize_text_removes_sensitive_free_text(source: str, placeholder: str) -> None:
    result = sanitize_text(source, policy=RedactionPolicy())

    assert placeholder in result
    for secret in SYNTHETIC_SECRETS:
        assert secret not in result


def test_sanitize_mapping_redacts_nested_keys_and_preserves_allowed_multiline() -> None:
    source = {
        "prompt": "первая строка\r\nвторая строка",
        "headers": {"authorization": "synthetic-access-token"},
        "oauth": {
            "client_secret": "SyntheticPassword123!",
            "nested": [{"cookie": "synthetic-cookie-value"}],
        },
    }

    result = sanitize_mapping(source, policy=RedactionPolicy())

    assert result == {
        "prompt": "первая строка\nвторая строка",
        "headers": {"authorization": REDACTED},
        "oauth": {
            "client_secret": REDACTED,
            "nested": [{"cookie": REDACTED}],
        },
    }


def test_sanitize_value_keeps_binary_as_metadata_only() -> None:
    raw = b"not-a-real-png"

    evidence = sanitize_value(
        {"mime_type": "image/png", "data": raw},
        policy=RedactionPolicy(),
    )

    assert evidence == {
        "mime_type": "image/png",
        "binary_bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def test_sanitize_text_marks_utf8_safe_truncation_and_full_digest() -> None:
    source = "АБВГД"

    result = sanitize_text(source, policy=RedactionPolicy(max_text_bytes=7))

    assert result == {
        "text": "АБВ",
        "truncated": True,
        "original_bytes": 10,
        "sha256": hashlib.sha256(source.encode()).hexdigest(),
    }


def test_sanitize_text_neutralizes_control_characters_without_flattening_lines() -> None:
    source = "one\r\ntwo\x00\x1bthree\rfour"

    result = sanitize_text(source, policy=RedactionPolicy())

    assert result == "one\ntwo  three\nfour"
