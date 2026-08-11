from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import timedelta

import pyotp
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone

from .models import (
    Invitation,
    MfaDevice,
    MfaLoginChallenge,
    RecoveryCode,
    Role,
    SensitiveSession,
    User,
    UserSession,
)


class MfaRequired(PermissionDenied):
    """Password is correct, but a second factor is required."""

    def __init__(
        self,
        message: str,
        *,
        challenge_token: str | None = None,
        enrollment_required: bool = False,
    ) -> None:
        super().__init__(message)
        self.challenge_token = challenge_token
        self.enrollment_required = enrollment_required


class LoginThrottled(PermissionDenied):
    """Authentication attempts exceeded the configured limit."""


@dataclass(frozen=True, slots=True)
class TotpEnrollment:
    secret: str
    provisioning_uri: str
    recovery_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SessionGrant:
    session: UserSession
    token: str


@dataclass(frozen=True, slots=True)
class SensitiveSessionGrant:
    session: SensitiveSession
    token: str


@dataclass(frozen=True, slots=True)
class OnboardingResult:
    user: User
    mfa_enrollment: TotpEnrollment | None
    session_grant: SessionGrant | None


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _encryption_key() -> bytes:
    try:
        key = base64.urlsafe_b64decode(settings.FBM_FIELD_ENCRYPTION_KEY)
    except (ValueError, TypeError) as exc:
        raise RuntimeError("invalid field encryption key") from exc
    if len(key) != 32:
        raise RuntimeError("field encryption key must decode to 32 bytes")
    return key


def _encrypt_totp_secret(secret: str, *, user_id: object) -> tuple[bytes, bytes]:
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(_encryption_key()).encrypt(
        nonce, secret.encode("ascii"), f"fbm:totp:{user_id}:v1".encode()
    )
    return nonce, ciphertext


def _decrypt_totp_secret(device: MfaDevice) -> str:
    plaintext = AESGCM(_encryption_key()).decrypt(
        bytes(device.nonce),
        bytes(device.encrypted_secret),
        f"fbm:totp:{device.user_id}:v{device.key_version}".encode(),
    )
    return plaintext.decode("ascii")


def create_invitation(
    *, email: str, role: Role, invited_by: User | None, valid_for: timedelta = timedelta(days=2)
) -> tuple[Invitation, str]:
    normalized_email = User.objects.normalize_email(email).lower()
    if User.objects.filter(email=normalized_email).exists():
        raise PermissionDenied("account already exists")
    raw_token = secrets.token_urlsafe(32)
    invitation = Invitation.objects.create(
        email=normalized_email,
        role=role,
        invited_by=invited_by,
        token_hash=_hash(raw_token),
        expires_at=timezone.now() + valid_for,
    )
    return invitation, raw_token


@transaction.atomic
def accept_invitation(*, raw_token: str, password: str, display_name: str = "") -> User:
    validate_password(password)
    now = timezone.now()
    try:
        invitation = Invitation.objects.select_for_update().get(token_hash=_hash(raw_token))
    except Invitation.DoesNotExist as exc:
        raise PermissionDenied("invalid invitation") from exc
    if invitation.accepted_at is not None or invitation.expires_at <= now:
        raise PermissionDenied("invalid invitation")
    if User.objects.filter(email=invitation.email).exists():
        raise PermissionDenied("account already exists")
    user = User.objects.create_user(
        email=invitation.email,
        password=password,
        display_name=display_name,
        role=invitation.role,
        invited_at=invitation.created_at,
    )
    invitation.accepted_at = now
    invitation.save(update_fields=("accepted_at",))
    return user


def enroll_totp(user: User) -> TotpEnrollment:
    secret = pyotp.random_base32()
    nonce, ciphertext = _encrypt_totp_secret(secret, user_id=user.id)
    with transaction.atomic():
        MfaDevice.objects.filter(user=user, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )
        device = MfaDevice.objects.create(user=user, nonce=nonce, encrypted_secret=ciphertext)
        raw_codes = tuple(secrets.token_hex(5) for _ in range(10))
        RecoveryCode.objects.bulk_create(
            [
                RecoveryCode(device=device, code_hash=make_password(code, hasher="argon2"))
                for code in raw_codes
            ]
        )
    return TotpEnrollment(
        secret=secret,
        provisioning_uri=pyotp.TOTP(secret).provisioning_uri(
            name=user.email, issuer_name="FBM Workspace"
        ),
        recovery_codes=raw_codes,
    )


@transaction.atomic
def accept_invitation_and_prepare_login(
    *, raw_token: str, password: str, display_name: str, fingerprint: str
) -> OnboardingResult:
    user = accept_invitation(raw_token=raw_token, password=password, display_name=display_name)
    if user.role.code in {"OWNER", "ADMIN"}:
        return OnboardingResult(user=user, mfa_enrollment=enroll_totp(user), session_grant=None)
    return OnboardingResult(
        user=user,
        mfa_enrollment=None,
        session_grant=create_user_session(user=user, fingerprint=fingerprint),
    )


def verify_totp(user: User, code: str) -> bool:
    now = timezone.now()
    for device in user.mfa_devices.filter(revoked_at__isnull=True):
        if pyotp.TOTP(_decrypt_totp_secret(device)).verify(code, valid_window=1):
            updates: list[str] = ["last_used_at"]
            device.last_used_at = now
            if device.confirmed_at is None:
                device.confirmed_at = now
                updates.append("confirmed_at")
            device.save(update_fields=updates)
            return True
    return False


@transaction.atomic
def verify_recovery_code(user: User, raw_code: str) -> bool:
    codes = RecoveryCode.objects.select_for_update().filter(
        device__user=user,
        device__confirmed_at__isnull=False,
        device__revoked_at__isnull=True,
        used_at__isnull=True,
    )
    for recovery_code in codes:
        if check_password(raw_code, recovery_code.code_hash):
            recovery_code.used_at = timezone.now()
            recovery_code.save(update_fields=("used_at",))
            return True
    return False


def _throttle_key(email: str, remote_addr: str) -> str:
    return "fbm:auth:" + _hash(f"{email.lower()}|{remote_addr}")


def password_login(
    *, email: str, password: str, remote_addr: str, fingerprint: str | None = None
) -> User:
    normalized = User.objects.normalize_email(email).lower()
    key = _throttle_key(normalized, remote_addr)
    failures = int(cache.get(key, 0))
    if failures >= settings.FBM_AUTH_FAILURE_LIMIT:
        raise LoginThrottled("authentication temporarily unavailable")
    try:
        user = User.objects.select_related("role").get(email=normalized, is_active=True)
    except User.DoesNotExist:
        user = None
    if user is None or not user.check_password(password):
        cache.set(key, failures + 1, timeout=settings.FBM_AUTH_FAILURE_WINDOW_SECONDS)
        raise PermissionDenied("invalid credentials")
    cache.delete(key)
    if user.role.code in {"OWNER", "ADMIN"}:
        if not user.mfa_devices.filter(revoked_at__isnull=True).exists():
            raise MfaRequired("MFA enrollment required", enrollment_required=True)
        raw_challenge = secrets.token_urlsafe(32)
        MfaLoginChallenge.objects.create(
            user=user,
            token_hash=_hash(raw_challenge),
            fingerprint_hash=_hash(fingerprint or remote_addr),
            expires_at=timezone.now() + timedelta(seconds=settings.FBM_MFA_CHALLENGE_SECONDS),
        )
        raise MfaRequired("second factor required", challenge_token=raw_challenge)
    return user


@transaction.atomic
def complete_mfa_login(*, challenge_token: str, code: str, fingerprint: str) -> SessionGrant:
    now = timezone.now()
    try:
        challenge = (
            MfaLoginChallenge.objects.select_for_update()
            .select_related("user")
            .get(token_hash=_hash(challenge_token))
        )
    except MfaLoginChallenge.DoesNotExist as exc:
        raise PermissionDenied("invalid MFA challenge") from exc
    if (
        challenge.consumed_at is not None
        or challenge.expires_at <= now
        or challenge.fingerprint_hash != _hash(fingerprint)
        or challenge.failed_attempts >= settings.FBM_MFA_CHALLENGE_ATTEMPTS
        or not challenge.user.is_active
    ):
        raise PermissionDenied("invalid MFA challenge")
    if not verify_totp(challenge.user, code) and not verify_recovery_code(challenge.user, code):
        challenge.failed_attempts += 1
        challenge.save(update_fields=("failed_attempts",))
        raise PermissionDenied("invalid MFA code")
    challenge.consumed_at = now
    challenge.save(update_fields=("consumed_at",))
    return create_user_session(user=challenge.user, fingerprint=fingerprint)


def create_user_session(*, user: User, fingerprint: str) -> SessionGrant:
    if not user.is_active:
        raise PermissionDenied("account disabled")
    now = timezone.now()
    raw_token = secrets.token_urlsafe(32)
    session = UserSession.objects.create(
        user=user,
        token_hash=_hash(raw_token),
        fingerprint_hash=_hash(fingerprint),
        idle_expires_at=now + timedelta(seconds=settings.FBM_SESSION_IDLE_SECONDS),
        absolute_expires_at=now + timedelta(seconds=settings.FBM_SESSION_ABSOLUTE_SECONDS),
    )
    return SessionGrant(session=session, token=raw_token)


@transaction.atomic
def authenticate_session(raw_token: str, *, fingerprint: str) -> UserSession:
    now = timezone.now()
    try:
        session = (
            UserSession.objects.select_for_update()
            .select_related("user", "user__role")
            .get(token_hash=_hash(raw_token))
        )
    except UserSession.DoesNotExist as exc:
        raise PermissionDenied("invalid session") from exc
    if (
        session.revoked_at is not None
        or not session.user.is_active
        or session.user.access_revoked_at is not None
        or session.fingerprint_hash != _hash(fingerprint)
        or session.idle_expires_at <= now
        or session.absolute_expires_at <= now
    ):
        raise PermissionDenied("invalid session")
    session.last_seen_at = now
    session.idle_expires_at = min(
        now + timedelta(seconds=settings.FBM_SESSION_IDLE_SECONDS), session.absolute_expires_at
    )
    session.save(update_fields=("last_seen_at", "idle_expires_at"))
    return session


def revoke_all_sessions(user: User) -> int:
    now = timezone.now()
    SensitiveSession.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=now)
    return UserSession.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=now)


def create_sensitive_session(
    *,
    user: User,
    base_session: UserSession,
    fingerprint: str,
    password: str,
    totp_code: str,
) -> SensitiveSessionGrant:
    now = timezone.now()
    if (
        not user.is_active
        or user.role.code != "OWNER"
        or base_session.user_id != user.id
        or base_session.revoked_at is not None
        or base_session.absolute_expires_at <= now
        or base_session.fingerprint_hash != _hash(fingerprint)
        or not user.check_password(password)
        or not verify_totp(user, totp_code)
    ):
        raise PermissionDenied("step-up denied")
    raw_token = secrets.token_urlsafe(32)
    session = SensitiveSession.objects.create(
        user=user,
        base_session=base_session,
        token_hash=_hash(raw_token),
        fingerprint_hash=_hash(fingerprint),
        expires_at=min(
            now + timedelta(seconds=settings.FBM_SENSITIVE_SESSION_SECONDS),
            base_session.absolute_expires_at,
        ),
    )
    return SensitiveSessionGrant(session=session, token=raw_token)


def require_sensitive_session(request: HttpRequest) -> SensitiveSession:
    raw_token = request.COOKIES.get(settings.FBM_SENSITIVE_COOKIE_NAME)
    base_session = getattr(request, "fbm_session", None)
    fingerprint = getattr(request, "fbm_fingerprint", "")
    user = getattr(request, "user", None)
    if not raw_token or base_session is None or user is None:
        raise PermissionDenied("step-up required")
    now = timezone.now()
    try:
        session = SensitiveSession.objects.select_related("user", "base_session").get(
            token_hash=_hash(raw_token),
            user=user,
            base_session=base_session,
            revoked_at__isnull=True,
            expires_at__gt=now,
            fingerprint_hash=_hash(fingerprint),
        )
    except SensitiveSession.DoesNotExist as exc:
        raise PermissionDenied("step-up required") from exc
    if user.role.code != "OWNER" or not user.is_active:
        raise PermissionDenied("step-up required")
    return session
