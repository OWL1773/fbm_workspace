from __future__ import annotations

import os

import pytest
from apps.files.services import ClamAvScanner
from django.conf import settings


@pytest.mark.integration
def test_clamav_accepts_clean_content_and_rejects_eicar(monkeypatch: pytest.MonkeyPatch) -> None:
    host = os.environ.get("FBM_TEST_CLAMAV_HOST")
    port = os.environ.get("FBM_TEST_CLAMAV_PORT")
    if host is None or port is None:
        pytest.skip("set FBM_TEST_CLAMAV_HOST and FBM_TEST_CLAMAV_PORT")

    monkeypatch.setattr(settings, "CLAMAV_HOST", host)
    monkeypatch.setattr(settings, "CLAMAV_PORT", int(port))
    scanner = ClamAvScanner()
    eicar = (
        b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-"
        b"STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
    )

    clean, clean_result = scanner.scan(b"synthetic clean attachment")
    infected, infected_result = scanner.scan(eicar)

    assert clean, clean_result
    assert not infected
    assert "FOUND" in infected_result
