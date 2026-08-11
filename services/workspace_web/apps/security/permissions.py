from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from apps.accounts.models import DatasetPermission, ProjectPermission, User


@dataclass(frozen=True, slots=True)
class AuthorizationDecision:
    allowed: bool
    reason_code: str


def authorize(actor: User, action: str, obj: object | None) -> AuthorizationDecision:
    if not actor.is_active or actor.access_revoked_at is not None:
        return AuthorizationDecision(False, "ACCOUNT_DISABLED")
    role_allows = actor.role.permissions.filter(codename=action).exists()
    if not role_allows:
        return AuthorizationDecision(False, "ROLE_CEILING")
    if actor.role.code == "OWNER" or obj is None:
        return AuthorizationDecision(True, "ROLE_ALLOWED")

    project_id = getattr(obj, "project_id", None)
    if isinstance(project_id, UUID):
        allowed = ProjectPermission.objects.filter(
            user=actor, project_id=project_id, permission__codename=action
        ).exists()
        return AuthorizationDecision(allowed, "OBJECT_ALLOWED" if allowed else "OBJECT_DENIED")

    dataset_id = getattr(obj, "dataset_id", None)
    if isinstance(dataset_id, UUID):
        allowed = DatasetPermission.objects.filter(
            user=actor, dataset_id=dataset_id, permission__codename=action
        ).exists()
        return AuthorizationDecision(allowed, "OBJECT_ALLOWED" if allowed else "OBJECT_DENIED")
    return AuthorizationDecision(False, "OBJECT_SCOPE_UNKNOWN")
