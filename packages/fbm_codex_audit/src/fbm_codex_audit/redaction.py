"""Mandatory redaction boundary for persisted Codex conversation content."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from fbm_common.redaction import contains_personal_compensation, redact_mapping

_CONTROL_CHARACTERS: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_PRIVATE_KEY: Final = re.compile(
    r"-----BEGIN [^-\r\n]*PRIVATE KEY-----.*?-----END [^-\r\n]*PRIVATE KEY-----",
    re.IGNORECASE | re.DOTALL,
)
_BEARER: Final = re.compile(r"(?i)\bauthorization\s*:\s*bearer\s+[^\s]+")
_COOKIE: Final = re.compile(r"(?im)\b(?:set-)?cookie\s*:[^\r\n]*")
_URI_CREDENTIALS: Final = re.compile(
    r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^@\s/]+@"
)
_ASSIGNMENTS: Final = (
    (
        re.compile(r"(?i)\baccess[_-]?token\s*[:=]\s*[^\s,;&]+"),
        "access_token=[REDACTED:ACCESS_TOKEN]",
    ),
    (
        re.compile(r"(?i)\brefresh[_-]?token\s*[:=]\s*[^\s,;&]+"),
        "refresh_token=[REDACTED:REFRESH_TOKEN]",
    ),
    (
        re.compile(r"(?i)\b(?:password|passwd|pwd)\s*[:=]\s*[^\s,;&]+"),
        "password=[REDACTED:PASSWORD]",
    ),
    (
        re.compile(r"(?i)\btotp(?:[_-]?secret)?\s*[:=]\s*[^\s,;&]+"),
        "totp_secret=[REDACTED:TOTP_SECRET]",
    ),
    (
        re.compile(r"(?i)\brecovery[_-]?code\s*[:=]\s*[^\s,;&]+"),
        "recovery_code=[REDACTED:RECOVERY_CODE]",
    ),
    (
        re.compile(r"(?i)\bfinance[_-]?(?:key|token)\s*[:=]\s*[^\s,;&]+"),
        "finance_key=[REDACTED:FINANCE_KEY]",
    ),
)
_ENGLISH_COMPENSATION: Final = re.compile(
    r"\b(?:employee\s+salary|salary\s+(?:for|of)\s+\w+|individual\s+rate|"
    r"personal\s+rate|hourly\s+rate\s+(?:for|of)\s+(?:an?\s+)?employee)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class RedactionPolicy:
    """Size and redaction policy applied before every durable append."""

    max_text_bytes: int = 1_048_576

    def __post_init__(self) -> None:
        if self.max_text_bytes < 1:
            raise ValueError("max_text_bytes must be positive")


def _redact_complete_text(value: str) -> str:
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    normalized = _CONTROL_CHARACTERS.sub(" ", normalized)
    normalized = _PRIVATE_KEY.sub("[REDACTED:PRIVATE_KEY]", normalized)
    normalized = _BEARER.sub("Authorization: [REDACTED:BEARER_TOKEN]", normalized)
    normalized = _COOKIE.sub("Cookie: [REDACTED:COOKIE]", normalized)
    normalized = _URI_CREDENTIALS.sub(r"\1[REDACTED:URI_CREDENTIALS]@", normalized)
    for pattern, replacement in _ASSIGNMENTS:
        normalized = pattern.sub(replacement, normalized)
    if contains_personal_compensation(normalized) or _ENGLISH_COMPENSATION.search(normalized):
        return "[REDACTED:PERSONAL_COMPENSATION]"
    return normalized


def sanitize_text(value: str, *, policy: RedactionPolicy) -> str | dict[str, object]:
    """Redact text and return explicit evidence if the permitted result is truncated."""

    sanitized = _redact_complete_text(value)
    encoded = sanitized.encode("utf-8")
    if len(encoded) <= policy.max_text_bytes:
        return sanitized
    retained = encoded[: policy.max_text_bytes].decode("utf-8", errors="ignore")
    return {
        "text": retained,
        "truncated": True,
        "original_bytes": len(encoded),
        "sha256": hashlib.sha256(encoded).hexdigest(),
    }


def _binary_evidence(value: Mapping[str, object]) -> dict[str, object] | None:
    data = value.get("data")
    mime_type = value.get("mime_type")
    if not isinstance(data, bytes) or not isinstance(mime_type, str):
        return None
    return {
        "mime_type": _redact_complete_text(mime_type),
        "binary_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def sanitize_value(value: object, *, policy: RedactionPolicy) -> object:
    """Recursively sanitize an untrusted hook/transcript value."""

    if isinstance(value, Mapping):
        binary = _binary_evidence(value)
        if binary is not None:
            return binary
        return sanitize_mapping(value, policy=policy)
    if isinstance(value, (list, tuple)):
        return [sanitize_value(item, policy=policy) for item in value]
    if isinstance(value, bytes):
        return {
            "binary_bytes": len(value),
            "sha256": hashlib.sha256(value).hexdigest(),
        }
    if isinstance(value, str):
        return sanitize_text(value, policy=policy)
    return value


def sanitize_mapping(
    value: Mapping[str, object], *, policy: RedactionPolicy
) -> dict[str, object]:
    """Apply structured-key redaction before recursive free-text redaction."""

    structured = redact_mapping(value, preserve_multiline=True)
    return {str(key): sanitize_value(item, policy=policy) for key, item in structured.items()}
