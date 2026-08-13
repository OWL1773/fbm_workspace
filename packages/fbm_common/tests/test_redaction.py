from __future__ import annotations

from copy import deepcopy

from fbm_common.redaction import contains_personal_compensation, redact_mapping


def test_redact_mapping_removes_nested_sensitive_values_without_mutating_input() -> None:
    source = {
        "password": "correct horse battery staple",
        "profile": {
            "access_token": "fbm_secret_token",
            "employee_salary": 350_000,
            "billing_rate": 4_500,
            "display_name": "Иван",
        },
        "events": [{"totp_secret": "BASE32VALUE", "status": "ok"}],
    }
    original = deepcopy(source)

    result = redact_mapping(source)

    assert result == {
        "password": "[REDACTED]",
        "profile": {
            "access_token": "[REDACTED]",
            "employee_salary": "[REDACTED]",
            "billing_rate": "[REDACTED]",
            "display_name": "Иван",
        },
        "events": [{"totp_secret": "[REDACTED]", "status": "ok"}],
    }
    assert source == original


def test_redact_mapping_neutralizes_log_injection_in_allowed_strings() -> None:
    result = redact_mapping(
        {
            "message": "first line\nforged event\r\nthird line",
            "rate_limit": 20,
        }
    )

    assert result == {
        "message": "first line forged event  third line",
        "rate_limit": 20,
    }


def test_redact_mapping_can_preserve_multiline_archive_text() -> None:
    result = redact_mapping(
        {"message": "первая строка\r\nвторая строка\rтретья"},
        preserve_multiline=True,
    )

    assert result == {"message": "первая строка\nвторая строка\nтретья"}


def test_personal_compensation_detection_does_not_block_legal_rates() -> None:
    assert contains_personal_compensation("Персональная ставка сотрудника — 5000 руб.")
    assert contains_personal_compensation("Оклад руководителя — 500000 руб.")
    assert not contains_personal_compensation("Процентная ставка НДС составляет 5%.")
