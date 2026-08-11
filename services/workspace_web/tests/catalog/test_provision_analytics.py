from __future__ import annotations

import json

import pytest
from apps.accounts.models import DatasetPermission, ProjectPermission, User
from apps.catalog.models import Dataset, DatasetField, DataSource
from apps.workspace.models import ActivityEvent, Client, Project, ProjectMember
from django.core.management import call_command
from django.utils import timezone

pytestmark = pytest.mark.django_db


def test_provision_fbm_analytics_is_idempotent_and_exposes_only_safe_fields(
    roles, capsys
) -> None:
    owner = User.objects.create_user(email="owner@example.test", role=roles["owner"])
    admin = User.objects.create_user(email="admin@example.test", role=roles["admin"])
    member = User.objects.create_user(email="sales@example.test", role=roles["member"])
    revoked = User.objects.create_user(
        email="revoked@example.test",
        role=roles["member"],
        is_active=False,
        access_revoked_at=timezone.now(),
    )

    for _ in range(2):
        call_command("provision_fbm_analytics", actor=owner.email)

    output = capsys.readouterr().out
    assert "password" not in output.casefold()
    assert "token" not in output.casefold()
    assert Client.objects.filter(slug="fbm-internal").count() == 1
    project = Project.objects.get(code="ANALYTICS")
    assert project.created_by == owner
    assert DataSource.objects.filter(project=project).count() == 2
    assert Dataset.objects.filter(project=project).count() == 4

    sources = {source.name: source for source in DataSource.objects.filter(project=project)}
    assert set(sources) == {"FBM API — социальные сети", "Maxstat — продуктовая аналитика"}
    assert sources["FBM API — социальные сети"].credential_file.endswith(
        "/bi-fbmapi-superset.json"
    )
    assert sources["Maxstat — продуктовая аналитика"].credential_file.endswith(
        "/bi-mindful42-superset.json"
    )
    for source in sources.values():
        source.full_clean()
        serialized = json.dumps(source.config).casefold()
        for forbidden in ("password", "credential", "secret", "token", "salary"):
            assert forbidden not in serialized

    expected_fields = {
        "fbm-social-overview": {
            "platform",
            "total_channels",
            "fresh_channels_7d",
            "fresh_channels_30d",
            "subscribers_total",
            "posts_known_total",
            "latest_snapshot",
            "lag_hours",
        },
        "maxstat-active-youtube-30d": {"active_youtube_channels"},
        "maxstat-api-activity": {
            "requests_total",
            "api_users_total",
            "active_users_7d",
            "active_users_30d",
            "requests_7d",
            "requests_30d",
            "first_request_at",
            "latest_request_at",
        },
        "maxstat-api-traffic": {
            "transport",
            "operation_group",
            "request_count",
            "unique_users",
            "requested_capacity",
            "average_duration_seconds",
        },
    }
    datasets = {item.slug: item for item in Dataset.objects.filter(project=project)}
    assert set(datasets) == set(expected_fields)
    for slug, names in expected_fields.items():
        dataset = datasets[slug]
        dataset.full_clean()
        assert set(dataset.fields.values_list("name", flat=True)) == names
        assert not dataset.fields.filter(
            name__in=(
                "password",
                "email",
                "salary",
                "gross_paid_rub",
                "refunded_rub",
                "net_revenue_rub",
            )
        ).exists()
        assert dataset.fields.filter(
            is_exposed=True,
            allowed_by_default=True,
            masking=DatasetField.Masking.NONE,
        ).count() == len(names)

    active_users = {owner.id, admin.id, member.id}
    assert set(ProjectMember.objects.filter(project=project).values_list("user_id", flat=True)) == (
        active_users
    )
    assert set(
        ProjectPermission.objects.filter(
            project_id=project.id,
            permission__codename="project.view",
        ).values_list("user_id", flat=True)
    ) == active_users
    for dataset in datasets.values():
        grants = DatasetPermission.objects.filter(dataset_id=dataset.id)
        assert set(grants.values_list("user_id", flat=True)) == active_users
        assert set(grants.values_list("permission__codename", flat=True)) == {
            "dataset.metadata",
            "dataset.preview",
            "dataset.query",
        }
    assert not ProjectMember.objects.filter(project=project, user=revoked).exists()
    assert (
        ActivityEvent.objects.filter(project=project, action="analytics.provisioned").count() == 1
    )
