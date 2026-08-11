from __future__ import annotations

from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max

from apps.accounts.models import User
from apps.workspace.models import ActivityEvent, Specification, SpecificationVersion

from .projects import project_for_action


@transaction.atomic
def create_specification(actor: User, *, project_id: UUID, title: str, body: str) -> Specification:
    project = project_for_action(actor, project_id, "project.edit")
    if not title.strip() or not body.strip():
        raise ValidationError("title and body are required")
    specification = Specification.objects.create(
        project=project, title=title.strip(), created_by=actor
    )
    SpecificationVersion.objects.create(
        specification=specification,
        version_number=1,
        body=body,
        created_by=actor,
    )
    ActivityEvent.objects.create(
        project=project,
        actor=actor,
        action="specification.created",
        resource_type="specification",
        resource_id=specification.id,
    )
    return specification


@transaction.atomic
def create_specification_version(
    actor: User, specification_id: UUID, *, body: str
) -> SpecificationVersion:
    if not body.strip():
        raise ValidationError("body is required")
    try:
        specification = (
            Specification.objects.select_for_update()
            .select_related("project")
            .get(pk=specification_id)
        )
    except Specification.DoesNotExist as exc:
        raise PermissionDenied("specification unavailable") from exc
    project_for_action(actor, specification.project_id, "project.edit")
    latest = specification.versions.aggregate(value=Max("version_number"))["value"] or 0
    version = SpecificationVersion.objects.create(
        specification=specification,
        version_number=latest + 1,
        body=body,
        created_by=actor,
    )
    ActivityEvent.objects.create(
        project=specification.project,
        actor=actor,
        action="specification.version_created",
        resource_type="specification_version",
        resource_id=version.id,
        metadata={"version_number": version.version_number},
    )
    return version
