"""Correlation identifier parsing and generation."""

from __future__ import annotations

import uuid


def new_correlation_id() -> uuid.UUID:
    """Generate a sortable UUID when supported, otherwise a random UUID."""

    uuid7 = getattr(uuid, "uuid7", None)
    return uuid7() if uuid7 is not None else uuid.uuid4()


def parse_correlation_id(value: str | None) -> uuid.UUID:
    """Parse a caller ID or replace missing/malformed input without leaking errors."""

    if value is not None:
        try:
            return uuid.UUID(value)
        except (ValueError, AttributeError):
            pass
    return new_correlation_id()

