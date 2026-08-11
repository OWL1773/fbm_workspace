from __future__ import annotations

import argparse
import base64
import os
import secrets
from pathlib import Path

from .config import FinanceSettings, load_master_key
from .repositories import PostgresFinanceRepository
from .service import FinanceService


def _write_new_private_file(path: Path, content: str) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as stream:
            stream.write(content)
            stream.write("\n")
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        raise


def _settings_repository() -> tuple[FinanceSettings, PostgresFinanceRepository, bytes]:
    settings = FinanceSettings.from_environment()
    return (
        settings,
        PostgresFinanceRepository(settings.database_url),
        load_master_key(settings.master_key_file),
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fbm-finance")
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate-master-key")
    generate.add_argument("--output", required=True, type=Path)
    commands.add_parser("rotate-finance-key")
    commands.add_parser("verify-encrypted-records")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "generate-master-key":
        encoded = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
        _write_new_private_file(args.output, encoded)
        print("Finance master key file created")
        return 0

    _, repository, master_key = _settings_repository()
    if args.command == "rotate-finance-key":
        version = repository.rotate_envelope_key(master_key)
        print(f"Finance data key rotated to version {version}")
        return 0

    if args.command == "verify-encrypted-records":
        service = FinanceService(master_key, repository)
        snapshots = repository.list_approved_snapshots()
        for snapshot in snapshots:
            service.get_owner_result(snapshot.id)
        print(f"Verified encrypted finance records: {len(snapshots)}")
        return 0
    raise RuntimeError("unknown finance command")


if __name__ == "__main__":
    raise SystemExit(main())
