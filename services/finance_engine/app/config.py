from __future__ import annotations

import base64
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from .crypto import AES_256_KEY_BYTES


def _read_secret_file(path: Path, *, label: str) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise RuntimeError(f"{label} file is unavailable") from exc
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise RuntimeError(f"{label} path must be a regular file")
        value = os.read(descriptor, 16_385)
        if len(value) > 16_384:
            raise RuntimeError(f"{label} file is too large")
        return value.strip()
    finally:
        os.close(descriptor)


def load_master_key(path: Path) -> bytes:
    encoded = _read_secret_file(path, label="finance master key")
    try:
        key = base64.b64decode(encoded, altchars=b"-_", validate=True)
    except ValueError as exc:
        raise RuntimeError("finance master key is not valid base64") from exc
    if len(key) != AES_256_KEY_BYTES:
        raise RuntimeError("finance master key must decode to 32 bytes")
    return key


def load_token(path: Path) -> str:
    raw = _read_secret_file(path, label="finance internal token")
    try:
        token = raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise RuntimeError("finance internal token must be ASCII") from exc
    if len(token) < 32 or any(character.isspace() for character in token):
        raise RuntimeError("finance internal token is invalid")
    return token


@dataclass(frozen=True, slots=True)
class FinanceSettings:
    database_url: str
    master_key_file: Path
    internal_token_file: Path

    @classmethod
    def from_environment(cls) -> FinanceSettings:
        values: dict[str, str] = {}
        for name in (
            "FINANCE_DATABASE_URL",
            "FINANCE_MASTER_KEY_FILE",
            "FINANCE_INTERNAL_TOKEN_FILE",
        ):
            value = os.environ.get(name, "").strip()
            if not value:
                raise RuntimeError(f"{name} is required")
            values[name] = value
        return cls(
            database_url=values["FINANCE_DATABASE_URL"],
            master_key_file=Path(values["FINANCE_MASTER_KEY_FILE"]),
            internal_token_file=Path(values["FINANCE_INTERNAL_TOKEN_FILE"]),
        )
