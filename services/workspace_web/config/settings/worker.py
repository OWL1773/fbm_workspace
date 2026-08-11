from __future__ import annotations

import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403

if "audit_writer" not in DATABASES:  # noqa: F405
    raise ImproperlyConfigured("AUDIT_DATABASE_URL is required")

CELERY_BROKER_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")
CELERY_RESULT_BACKEND = CELERY_BROKER_URL
