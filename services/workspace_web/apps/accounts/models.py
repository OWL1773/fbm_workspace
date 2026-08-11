from __future__ import annotations

import uuid
from typing import ClassVar

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.utils import timezone


class UuidModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        abstract = True


class Permission(UuidModel):
    codename = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=255)

    def __str__(self) -> str:
        return self.codename


class Role(UuidModel):
    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=100)
    rank = models.PositiveSmallIntegerField()
    permissions = models.ManyToManyField(Permission, related_name="roles", blank=True)

    def __str__(self) -> str:
        return self.code


class UserManager(BaseUserManager["User"]):
    use_in_migrations = True

    def create_user(self, email: str, password: str | None = None, **extra_fields: object) -> User:
        if not email:
            raise ValueError("email is required")
        user = self.model(email=self.normalize_email(email).lower(), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(
        self, email: str, password: str | None = None, **extra_fields: object
    ) -> User:
        extra_fields.setdefault("is_active", True)
        user = self.create_user(email, password, **extra_fields)
        if user.role_id is None or user.role.code != "OWNER":
            raise ValueError("superuser must have OWNER role")
        return user


class User(UuidModel, AbstractBaseUser):
    email = models.EmailField(unique=True)
    display_name = models.CharField(max_length=160, blank=True)
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="users")
    is_active = models.BooleanField(default=True)
    invited_at = models.DateTimeField(default=timezone.now)
    access_revoked_at = models.DateTimeField(null=True, blank=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = []

    @property
    def is_staff(self) -> bool:
        return self.is_active and self.role.code in {"OWNER", "ADMIN"}

    @property
    def is_superuser(self) -> bool:
        return self.is_active and self.role.code == "OWNER"

    def has_perm(self, perm: str, obj: object | None = None) -> bool:
        from apps.security.permissions import authorize

        return authorize(self, perm, obj).allowed

    def has_module_perms(self, app_label: str) -> bool:
        return self.is_staff

    def __str__(self) -> str:
        return self.email


class Invitation(UuidModel):
    email = models.EmailField()
    role = models.ForeignKey(Role, on_delete=models.PROTECT)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    invited_by = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="sent_invitations"
    )


class MfaDevice(UuidModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="mfa_devices")
    label = models.CharField(max_length=100, default="Основное устройство")
    encrypted_secret = models.BinaryField()
    nonce = models.BinaryField()
    key_version = models.PositiveIntegerField(default=1)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)


class RecoveryCode(UuidModel):
    device = models.ForeignKey(MfaDevice, on_delete=models.CASCADE, related_name="recovery_codes")
    code_hash = models.CharField(max_length=255)
    used_at = models.DateTimeField(null=True, blank=True)


class MfaLoginChallenge(UuidModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="mfa_login_challenges")
    token_hash = models.CharField(max_length=64, unique=True)
    fingerprint_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)


class UserSession(UuidModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sessions")
    token_hash = models.CharField(max_length=64, unique=True)
    fingerprint_hash = models.CharField(max_length=64)
    last_seen_at = models.DateTimeField(default=timezone.now)
    idle_expires_at = models.DateTimeField()
    absolute_expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)


class SensitiveSession(UuidModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sensitive_sessions")
    base_session = models.ForeignKey(UserSession, on_delete=models.CASCADE, related_name="step_ups")
    token_hash = models.CharField(max_length=64, unique=True)
    fingerprint_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)


class ProjectPermission(UuidModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="project_permissions")
    project_id = models.UUIDField()
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE)

    class Meta:
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=("user", "project_id", "permission"), name="unique_user_project_permission"
            )
        ]


class DatasetPermission(UuidModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="dataset_permissions")
    dataset_id = models.UUIDField()
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE)

    class Meta:
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=("user", "dataset_id", "permission"), name="unique_user_dataset_permission"
            )
        ]
