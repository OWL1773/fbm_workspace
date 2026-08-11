from __future__ import annotations

import csv
import io

import pytest
from fbm_common.export_safety import csv_bytes, sanitize_spreadsheet_cell


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_spreadsheet_formula_prefixes_are_neutralized(prefix: str) -> None:
    canary = prefix + "SUM(1,1)"

    sanitized = sanitize_spreadsheet_cell(canary)

    assert sanitized == "'" + canary
    assert not sanitized.startswith(tuple("=+-@\t\r"))


def test_csv_builder_sanitizes_every_heading_and_cell() -> None:
    content = csv_bytes(
        columns=["name", "=danger"],
        rows=[{"name": "+formula", "=danger": "\tformula"}],
    )
    parsed = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))

    assert parsed == [["name", "'=danger"], ["'+formula", "'\tformula"]]
