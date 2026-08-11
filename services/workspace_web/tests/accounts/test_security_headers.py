from __future__ import annotations

import pytest

pytestmark = pytest.mark.django_db


def test_sensitive_auth_response_is_never_cacheable(client) -> None:
    response = client.get("/auth/mfa/complete/")

    assert response["Cache-Control"] == "no-store, max-age=0"
    assert response["Pragma"] == "no-cache"
