from __future__ import annotations

import pytest
from apps.accounts.models import Permission, ProjectPermission, Role, User
from apps.workspace.models import Client, Project, ProjectMember
from playwright.sync_api import sync_playwright

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.e2e]


def test_member_logs_in_and_opens_authorized_project(live_server) -> None:
    project_view = Permission.objects.create(
        codename="project.view", description="Просмотр проектов"
    )
    member_role = Role.objects.create(code="MEMBER", name="Участник", rank=20)
    member_role.permissions.add(project_view)
    owner_role = Role.objects.create(code="OWNER", name="Владелец", rank=100)
    owner_role.permissions.add(project_view)
    member = User.objects.create_user(
        email="browser@example.test",
        password="correct horse battery staple",
        role=member_role,
        display_name="Тестовый участник",
    )
    owner = User.objects.create_user(email="owner@example.test", role=owner_role)
    project = Project.objects.create(
        client=Client.objects.create(name="Браузерный клиент", slug="browser-client"),
        name="Браузерный проект",
        code="BROWSER",
        description="Проект для сквозной проверки",
        created_by=owner,
    )
    ProjectMember.objects.create(project=project, user=member)
    ProjectPermission.objects.create(
        user=member, project_id=project.id, permission=project_view
    )

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(f"{live_server.url}/auth/login/")
        page.get_by_label("Электронная почта").fill(member.email)
        page.get_by_label("Пароль").fill("correct horse battery staple")
        page.get_by_role("button", name="Войти").click()

        page.get_by_role("link", name="Проекты", exact=True).click()
        page.get_by_role("link", name=project.name).click()

        assert page.get_by_role("heading", name=project.name).is_visible()
        assert page.get_by_text("Проект для сквозной проверки").is_visible()
        browser.close()
