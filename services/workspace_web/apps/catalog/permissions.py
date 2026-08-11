from __future__ import annotations

from uuid import UUID

from apps.accounts.models import DatasetPermission, User

from .models import Dataset, DatasetField, DatasetFieldGrant


def can_use_dataset(actor: User, dataset: Dataset, action: str) -> bool:
    if not actor.is_active or actor.access_revoked_at is not None:
        return False
    if not dataset.is_enabled or not dataset.source.is_enabled:
        return False
    if not actor.role.permissions.filter(codename=action).exists():
        return False
    if actor.role.code == "OWNER":
        return True
    return DatasetPermission.objects.filter(
        user=actor,
        dataset_id=dataset.id,
        permission__codename=action,
    ).exists()


def allowed_field_ids(actor: User, dataset: Dataset, *, for_filter: bool = False) -> set[UUID]:
    defaults = dataset.fields.filter(is_exposed=True, allowed_by_default=True)
    allowed = set(defaults.values_list("id", flat=True))
    grants = DatasetFieldGrant.objects.filter(
        user=actor,
        field__dataset=dataset,
        field__is_exposed=True,
        can_view=True,
    )
    if for_filter:
        grants = grants.filter(can_filter=True)
    allowed.update(grants.values_list("field_id", flat=True))
    return allowed


def field_is_allowed(
    actor: User, dataset: Dataset, field: DatasetField, *, for_filter: bool = False
) -> bool:
    if not field.is_exposed or field.dataset_id != dataset.id:
        return False
    if field.allowed_by_default:
        return True
    return field.id in allowed_field_ids(actor, dataset, for_filter=for_filter)
