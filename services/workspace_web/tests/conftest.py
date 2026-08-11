from __future__ import annotations

import pytest


@pytest.fixture
def roles(db):
    from apps.accounts.models import Permission, Role

    permissions = {
        codename: Permission.objects.create(codename=codename, description=codename)
        for codename in ("project.view", "project.edit", "finance.detail")
    }
    owner = Role.objects.create(code="OWNER", name="Владелец", rank=100)
    owner.permissions.set(permissions.values())
    admin = Role.objects.create(code="ADMIN", name="Администратор", rank=80)
    admin.permissions.set([permissions["project.view"], permissions["project.edit"]])
    member = Role.objects.create(code="MEMBER", name="Участник", rank=20)
    member.permissions.set([permissions["project.view"]])
    return {"owner": owner, "admin": admin, "member": member, "permissions": permissions}
