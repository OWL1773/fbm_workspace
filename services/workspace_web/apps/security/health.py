from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.db import connections


@dataclass(frozen=True)
class OperationalHealth:
    database: str
    disk: str
    backup: str
    free_bytes: int
    last_backup_at: datetime | None

    @property
    def ready(self) -> bool:
        return self.database == "ok" and self.disk == "ok"


def _backup_health(now: datetime) -> tuple[str, datetime | None]:
    status_path = Path(settings.BACKUP_STATUS_FILE)
    try:
        payload = json.loads(status_path.read_text(encoding="utf-8"))
        completed_at = datetime.fromisoformat(payload["completed_at"].replace("Z", "+00:00"))
        if completed_at.tzinfo is None:
            return "invalid", None
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return "missing", None
    age_seconds = (now - completed_at.astimezone(UTC)).total_seconds()
    if age_seconds < 0 or age_seconds > settings.FBM_MAX_BACKUP_AGE_SECONDS:
        return "stale", completed_at
    return "ok", completed_at


def collect_operational_health(*, now: datetime | None = None) -> OperationalHealth:
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        database = "ok"
    except Exception:
        database = "unavailable"

    try:
        free_bytes = shutil.disk_usage(settings.BASE_DIR).free
        disk = "ok" if free_bytes >= settings.FBM_MIN_FREE_BYTES else "low"
    except OSError:
        free_bytes = 0
        disk = "unavailable"

    backup, last_backup_at = _backup_health(now or datetime.now(UTC))
    return OperationalHealth(
        database=database,
        disk=disk,
        backup=backup,
        free_bytes=free_bytes,
        last_backup_at=last_backup_at,
    )
