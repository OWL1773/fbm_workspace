from __future__ import annotations

from uuid import uuid4

import pytest


@pytest.fixture
def channel_catalog(db, roles):
    from apps.accounts.models import DatasetPermission, User
    from apps.catalog.models import Dataset, DatasetField, DataSource
    from apps.workspace.models import Client, Project

    member = User.objects.create_user(
        email=f"analyst-{uuid4().hex[:8]}@example.test",
        password="long synthetic password",
        role=roles["member"],
    )

    client = Client.objects.create(name="Synthetic", slug=f"synthetic-{uuid4().hex[:8]}")
    project = Project.objects.create(
        client=client,
        name="MaxStat",
        code=f"MAX-{uuid4().hex[:6]}",
        created_by=member,
    )
    source = DataSource.objects.create(
        project=project,
        name="Synthetic channels",
        adapter_type=DataSource.AdapterType.MOCK,
        config={
            "rows": [
                {
                    "id": 1,
                    "platform": "youtube",
                    "status": "active",
                    "channel_name": "One",
                    "salary": "SALARY-CANARY-111",
                },
                {
                    "id": 2,
                    "platform": "youtube",
                    "status": "active",
                    "channel_name": "Two",
                    "salary": "SALARY-CANARY-222",
                },
                {
                    "id": 3,
                    "platform": "telegram",
                    "status": "active",
                    "channel_name": "Three",
                    "salary": "SALARY-CANARY-333",
                },
                {
                    "id": 4,
                    "platform": "youtube",
                    "status": "inactive",
                    "channel_name": "Four",
                    "salary": "SALARY-CANARY-444",
                },
            ]
        },
    )
    dataset = Dataset.objects.create(
        project=project,
        source=source,
        name="Каналы",
        slug=f"channels-{uuid4().hex[:8]}",
        source_identifier="channels",
        classification=Dataset.Classification.INTERNAL,
        sync_row_limit=200,
        max_result_rows=1000,
        max_result_bytes=64_000,
    )
    fields = {
        "channel_count": DatasetField.objects.create(
            dataset=dataset,
            name="channel_count",
            label="Количество каналов",
            source_name="id",
            kind=DatasetField.Kind.METRIC,
            aggregation=DatasetField.Aggregation.COUNT,
            allowed_by_default=True,
        ),
        "platform": DatasetField.objects.create(
            dataset=dataset,
            name="platform",
            label="Платформа",
            source_name="platform",
            kind=DatasetField.Kind.DIMENSION,
            filterable=True,
            sortable=True,
            allowed_by_default=True,
        ),
        "status": DatasetField.objects.create(
            dataset=dataset,
            name="status",
            label="Статус",
            source_name="status",
            kind=DatasetField.Kind.DIMENSION,
            filterable=True,
            allowed_by_default=True,
        ),
        "channel_name": DatasetField.objects.create(
            dataset=dataset,
            name="channel_name",
            label="Канал",
            source_name="channel_name",
            kind=DatasetField.Kind.DIMENSION,
            masking=DatasetField.Masking.PARTIAL,
            allowed_by_default=True,
        ),
        "salary": DatasetField.objects.create(
            dataset=dataset,
            name="salary",
            label="Private salary",
            source_name="salary",
            kind=DatasetField.Kind.DIMENSION,
            filterable=True,
            is_exposed=False,
            allowed_by_default=False,
        ),
    }
    for codename in ("dataset.metadata", "dataset.preview", "dataset.query"):
        DatasetPermission.objects.create(
            user=member,
            dataset_id=dataset.id,
            permission=roles["permissions"][codename],
        )
    return {
        "member": member,
        "project": project,
        "source": source,
        "dataset": dataset,
        "fields": fields,
    }
