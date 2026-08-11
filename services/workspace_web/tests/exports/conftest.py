from __future__ import annotations

from uuid import uuid4

import pytest


@pytest.fixture
def export_catalog(db, roles):
    from apps.accounts.models import DatasetPermission, User
    from apps.catalog.models import Dataset, DatasetField, DataSource
    from apps.workspace.models import Client, Project

    member = User.objects.create_user(
        email=f"exporter-{uuid4().hex[:8]}@example.test",
        password="long synthetic password",
        role=roles["member"],
    )
    owner = User.objects.create_user(
        email=f"owner-{uuid4().hex[:8]}@example.test",
        password="long synthetic password",
        role=roles["owner"],
    )
    client = Client.objects.create(name="Synthetic export", slug=f"export-{uuid4().hex[:8]}")
    project = Project.objects.create(
        client=client,
        name="Export",
        code=f"EXP-{uuid4().hex[:6]}",
        created_by=owner,
    )
    source = DataSource.objects.create(
        project=project,
        name="Export rows",
        adapter_type=DataSource.AdapterType.MOCK,
        config={
            "rows": [
                {"id": 1, "name": "=FORMULA-CANARY", "status": "active"},
                {"id": 2, "name": "Safe", "status": "active"},
            ]
        },
    )
    dataset = Dataset.objects.create(
        project=project,
        source=source,
        name="Экспорт",
        slug=f"exports-{uuid4().hex[:8]}",
        source_identifier="export_rows",
        classification=Dataset.Classification.INTERNAL,
        sync_row_limit=200,
        max_result_rows=1000,
        max_result_bytes=1_000_000,
    )
    DatasetField.objects.create(
        dataset=dataset,
        name="row_count",
        label="Строки",
        source_name="id",
        kind=DatasetField.Kind.METRIC,
        aggregation=DatasetField.Aggregation.COUNT,
        allowed_by_default=True,
    )
    DatasetField.objects.create(
        dataset=dataset,
        name="name",
        label="Имя",
        source_name="name",
        kind=DatasetField.Kind.DIMENSION,
        allowed_by_default=True,
    )
    for codename in ("dataset.query", "dataset.preview", "dataset.export"):
        DatasetPermission.objects.create(
            user=member,
            dataset_id=dataset.id,
            permission=roles["permissions"][codename],
        )
    return {"member": member, "owner": owner, "dataset": dataset, "source": source}
