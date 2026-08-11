"""Central redaction primitives for structured logs and audit metadata."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

REDACTED: Final = "[REDACTED]"
SENSITIVE_KEYS: Final = frozenset({"password", "token", "salary", "rate", "secret"})
_KEY_SEPARATOR = re.compile(r"[^a-z0-9]+")
_PERSONAL_COMPENSATION = re.compile(
    r"(?:зарплат\w*|оклад\w*|(?:индивидуальн|персональн|часов)\w*\s+ставк\w*|"
    r"ставк\w*(?:\s+\S+){0,3}\s+(?:сотрудник|работник|руководител|директор)\w*)",
    re.IGNORECASE,
)


def _is_sensitive_key(key: str) -> bool:
    normalized = _KEY_SEPARATOR.sub("_", key.casefold()).strip("_")
    return normalized in SENSITIVE_KEYS or any(
        normalized.endswith(f"_{suffix}") for suffix in SENSITIVE_KEYS
    )


def _sanitize_value(value: object) -> object:
    if isinstance(value, Mapping):
        return {
            str(key): REDACTED if _is_sensitive_key(str(key)) else _sanitize_value(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, str):
        return value.replace("\r", " ").replace("\n", " ")
    return value


def redact_mapping(value: Mapping[str, object]) -> dict[str, object]:
    """Return a recursively sanitized copy safe for structured metadata."""

    return {
        str(key): REDACTED if _is_sensitive_key(str(key)) else _sanitize_value(item)
        for key, item in value.items()
    }


def contains_personal_compensation(value: str) -> bool:
    """Detect personal compensation wording without blocking ordinary contractual rates."""

    return _PERSONAL_COMPENSATION.search(value) is not None
