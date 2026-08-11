from __future__ import annotations

import base64
import stat
from pathlib import Path

import pytest
from app.cli import main
from app.config import FinanceSettings, load_master_key, load_token


def test_generate_master_key_creates_private_file_without_printing_secret(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "finance-master-key"

    assert main(["generate-master-key", "--output", str(target)]) == 0

    captured = capsys.readouterr()
    raw = target.read_text(encoding="ascii").strip()
    assert len(base64.urlsafe_b64decode(raw)) == 32
    assert raw not in captured.out
    assert raw not in captured.err
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        main(["generate-master-key", "--output", str(target)])


def test_secret_loaders_reject_bad_values(tmp_path: Path) -> None:
    master_path = tmp_path / "master"
    token_path = tmp_path / "token"
    master_path.write_text("not-base64", encoding="ascii")
    token_path.write_text("short", encoding="utf-8")

    with pytest.raises(RuntimeError, match="master key"):
        load_master_key(master_path)
    with pytest.raises(RuntimeError, match="internal token"):
        load_token(token_path)


def test_settings_require_explicit_secret_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "FINANCE_DATABASE_URL",
        "FINANCE_MASTER_KEY_FILE",
        "FINANCE_INTERNAL_TOKEN_FILE",
    ):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(RuntimeError, match="FINANCE_DATABASE_URL"):
        FinanceSettings.from_environment()
