from __future__ import annotations

import pytest


@pytest.fixture
def roles(db):
    from apps.accounts.models import Permission, Role

    permissions = {
        codename: Permission.objects.create(codename=codename, description=codename)
        for codename in (
            "project.view",
            "project.edit",
            "finance.summary",
            "finance.detail",
            "dataset.metadata",
            "dataset.preview",
            "dataset.query",
            "dataset.export",
            "export.approve",
        )
    }
    owner = Role.objects.create(code="OWNER", name="Владелец", rank=100)
    owner.permissions.set(permissions.values())
    admin = Role.objects.create(code="ADMIN", name="Администратор", rank=80)
    admin.permissions.set(
        [
            permissions["project.view"],
            permissions["project.edit"],
            permissions["finance.summary"],
            permissions["dataset.metadata"],
            permissions["dataset.preview"],
            permissions["dataset.query"],
            permissions["dataset.export"],
        ]
    )
    member = Role.objects.create(code="MEMBER", name="Участник", rank=20)
    member.permissions.set(
        [
            permissions["project.view"],
            permissions["finance.summary"],
            permissions["dataset.metadata"],
            permissions["dataset.preview"],
            permissions["dataset.query"],
            permissions["dataset.export"],
        ]
    )
    return {"owner": owner, "admin": admin, "member": member, "permissions": permissions}


@pytest.fixture
def authenticated_client(client):
    from apps.accounts.services import create_user_session
    from apps.security.middleware import request_fingerprint
    from django.conf import settings
    from django.test import RequestFactory

    def authenticate(user):
        request = RequestFactory().get("/", REMOTE_ADDR="127.0.0.1")
        grant = create_user_session(user=user, fingerprint=request_fingerprint(request))
        client.cookies[settings.FBM_SESSION_COOKIE_NAME] = grant.token
        return client

    return authenticate
