from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fbm_codex_audit.canonical import canonical_json_bytes


def test_canonical_json_is_order_independent_normalized_and_utc() -> None:
    first = {"b": "e\u0301", "a": datetime(2026, 8, 13, 12, tzinfo=UTC)}
    second = {"a": datetime(2026, 8, 13, 12, tzinfo=UTC), "b": "é"}

    assert canonical_json_bytes(first) == canonical_json_bytes(second)
    assert canonical_json_bytes(first) == b'{"a":"2026-08-13T12:00:00Z","b":"\xc3\xa9"}'


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_canonical_json_rejects_non_finite_numbers(value: float) -> None:
    with pytest.raises(ValueError, match="finite"):
        canonical_json_bytes({"value": value})
