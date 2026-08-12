from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import unquote, urlparse

BASE_DIR = Path(__file__).resolve().parents[2]

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
DEBUG = False
ALLOWED_HOSTS = [
    host for host in os.environ.get("FBM_ALLOWED_HOSTS", "fbm.internal").split(",") if host
]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.accounts",
    "apps.audit",
    "apps.catalog",
    "apps.contracts",
    "apps.estimates",
    "apps.exports",
    "apps.files",
    "apps.knowledge",
    "apps.oauth",
    "apps.security",
    "apps.security_center",
    "apps.workspace",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.security.middleware.FbmSessionMiddleware",
    "apps.security_center.middleware.EmergencyLockMiddleware",
    "apps.security.middleware.SensitiveNoStoreMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]


def _postgres_database(url: str, *, search_path: str = "workspace,public") -> dict[str, object]:
    parsed = urlparse(url)
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": parsed.path.removeprefix("/"),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "postgres",
        "PORT": parsed.port or 5432,
        "CONN_MAX_AGE": 60,
        "OPTIONS": {"options": f"-c search_path={search_path}"},
    }


DATABASES = {
    "default": _postgres_database(
        os.environ.get("WORKSPACE_DATABASE_URL", "postgresql://fbm_workspace@postgres:5432/fbm")
    )
}
if audit_writer_url := os.environ.get("AUDIT_DATABASE_URL"):
    DATABASES["audit_writer"] = _postgres_database(audit_writer_url, search_path="audit,public")
if audit_reader_url := os.environ.get("AUDIT_READER_DATABASE_URL"):
    DATABASES["audit_reader"] = _postgres_database(audit_reader_url, search_path="audit,public")

AUTH_USER_MODEL = "accounts.User"
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

LANGUAGE_CODE = "ru-ru"
TIME_ZONE = os.environ.get("FBM_TIME_ZONE", "Europe/Moscow")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

FBM_SESSION_COOKIE_NAME = "fbm_session"
FBM_SENSITIVE_COOKIE_NAME = "fbm_sensitive"
FBM_SESSION_IDLE_SECONDS = 30 * 60
FBM_SESSION_ABSOLUTE_SECONDS = 12 * 60 * 60
FBM_SENSITIVE_SESSION_SECONDS = 15 * 60
FBM_MFA_CHALLENGE_SECONDS = 5 * 60
FBM_MFA_CHALLENGE_ATTEMPTS = 5
FBM_AUTH_FAILURE_LIMIT = 5
FBM_AUTH_FAILURE_WINDOW_SECONDS = 5 * 60
FBM_FIELD_ENCRYPTION_KEY = os.environ.get("FIELD_ENCRYPTION_KEY", "")
FBM_PUBLIC_ORIGIN = os.environ.get("FBM_PUBLIC_ORIGIN", "https://fbm.internal").rstrip("/")
FBM_MCP_RESOURCE = os.environ.get("FBM_MCP_RESOURCE", f"{FBM_PUBLIC_ORIGIN}/mcp").rstrip("/")
FBM_OAUTH_ALLOWED_REDIRECT_ORIGINS = [
    origin.rstrip("/")
    for origin in os.environ.get("FBM_OAUTH_ALLOWED_REDIRECT_ORIGINS", "").split(",")
    if origin
]
FBM_OAUTH_ACCESS_SECONDS = 60 * 60
FBM_OAUTH_REFRESH_SECONDS = 30 * 24 * 60 * 60
MCP_INTERNAL_TOKEN_FILE = os.environ.get(
    "MCP_INTERNAL_TOKEN_FILE", "/run/secrets/mcp_internal_token"
)
FBM_UPLOAD_MAX_BYTES = 25 * 1024 * 1024
FBM_MIN_FREE_BYTES = int(os.environ.get("FBM_MIN_FREE_BYTES", str(5 * 1024 * 1024 * 1024)))
FBM_MAX_BACKUP_AGE_SECONDS = int(os.environ.get("FBM_MAX_BACKUP_AGE_SECONDS", str(26 * 60 * 60)))
BACKUP_STATUS_FILE = os.environ.get(
    "BACKUP_STATUS_FILE", "/var/lib/fbm/backup-status/last-success.json"
)
FBM_ZIP_MAX_FILES = 1_000
FBM_ZIP_MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
FBM_ZIP_MAX_COMPRESSION_RATIO = 100
MINIO_ENDPOINT = os.environ.get("MINIO_ENDPOINT", "http://minio:9000")
MINIO_ACCESS_KEY = os.environ.get("MINIO_ACCESS_KEY", "")
MINIO_SECRET_KEY = os.environ.get("MINIO_SECRET_KEY", "")
MINIO_ATTACHMENTS_BUCKET = os.environ.get("MINIO_ATTACHMENTS_BUCKET", "fbm-attachments")
MINIO_EXPORTS_BUCKET = os.environ.get("MINIO_EXPORTS_BUCKET", "fbm-exports")
MINIO_EXPORT_ACCESS_KEY = os.environ.get("MINIO_EXPORT_ACCESS_KEY", "")
MINIO_EXPORT_SECRET_KEY = os.environ.get("MINIO_EXPORT_SECRET_KEY", "")
MINIO_EXPORT_DOWNLOAD_ACCESS_KEY = os.environ.get("MINIO_EXPORT_DOWNLOAD_ACCESS_KEY", "")
MINIO_EXPORT_DOWNLOAD_SECRET_KEY = os.environ.get("MINIO_EXPORT_DOWNLOAD_SECRET_KEY", "")
CLAMAV_HOST = os.environ.get("CLAMAV_HOST", "clamav")
CLAMAV_PORT = int(os.environ.get("CLAMAV_PORT", "3310"))
FINANCE_ENGINE_URL = os.environ.get("FINANCE_ENGINE_URL", "http://finance-engine:8001")
FINANCE_INTERNAL_TOKEN_FILE = os.environ.get(
    "FINANCE_INTERNAL_TOKEN_FILE", "/run/secrets/finance_internal_token"
)
FINANCE_INTERNAL_TOKEN_SHA256 = os.environ.get("FINANCE_INTERNAL_TOKEN_SHA256", "")
DATA_SOURCE_SECRET_ROOT = os.environ.get(
    "DATA_SOURCE_SECRET_ROOT", "/run/secrets/data-sources"
)
CELERY_TASK_ROUTES = {
    "apps.catalog.tasks.run_query_job": {"queue": "queries"},
    "apps.exports.tasks.generate_export_artifact": {"queue": "exports"},
    "apps.files.tasks.scan_attachment_task": {"queue": "security"},
}
