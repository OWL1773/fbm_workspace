from __future__ import annotations

from uuid import UUID

from fbm_common.correlation import new_correlation_id, parse_correlation_id


def test_parse_correlation_id_preserves_a_valid_uuid() -> None:
    expected = UUID("123e4567-e89b-42d3-a456-426614174000")

    assert parse_correlation_id(str(expected)) == expected


def test_parse_correlation_id_replaces_missing_or_invalid_values() -> None:
    missing = parse_correlation_id(None)
    invalid = parse_correlation_id("not-a-uuid")

    assert isinstance(missing, UUID)
    assert isinstance(invalid, UUID)
    assert missing != invalid
    assert missing.version in {4, 7}
    assert invalid.version in {4, 7}


def test_new_correlation_id_returns_unique_supported_uuids() -> None:
    first = new_correlation_id()
    second = new_correlation_id()

    assert first != second
    assert first.version in {4, 7}
    assert second.version in {4, 7}

