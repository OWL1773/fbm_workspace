from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKUP = PROJECT_ROOT / "infra/backup/backup.sh"
RESTORE = PROJECT_ROOT / "infra/backup/restore.sh"
VERIFY = PROJECT_ROOT / "infra/backup/verify-restore.sh"


def _synthetic_source(root: Path) -> Path:
    source = root / "source"
    (source / "postgres").mkdir(parents=True)
    (source / "minio/fbm-attachments").mkdir(parents=True)
    (source / "minio/fbm-exports").mkdir(parents=True)
    (source / "postgres/fbm.dump").write_bytes(b"synthetic-postgresql-custom-dump")
    (source / "minio/fbm-attachments/one.bin").write_bytes(b"attachment-object")
    (source / "minio/fbm-exports/two.csv").write_text("metric,value\nchannels,2\n")
    (source / "audit-checkpoint.json").write_text(
        json.dumps({"sequence_no": 42, "event_hash": "a" * 64})
    )
    (source / "config-inventory.json").write_text(
        json.dumps({"image_tag": "synthetic", "services": ["postgres", "minio"]})
    )
    return source


@pytest.mark.integration
def test_backup_bundle_and_offline_restore_verification_detect_tampering(tmp_path: Path) -> None:
    source = _synthetic_source(tmp_path)
    bundle = tmp_path / "bundle"
    environment = os.environ | {
        "FBM_BACKUP_TEST_MODE": "1",
        "SYNTHETIC_SECRET_CANARY": "BACKUP-PASSWORD-MUST-NOT-PRINT",
    }

    created = subprocess.run(  # noqa: S603 - fixed repository script with synthetic paths
        [
            str(BACKUP),
            "--test-source",
            str(source),
            "--test-output",
            str(bundle),
        ],
        cwd=PROJECT_ROOT,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )

    assert created.returncode == 0, created.stderr
    assert "BACKUP-PASSWORD-MUST-NOT-PRINT" not in created.stdout + created.stderr
    manifest = json.loads((bundle / "manifest.json").read_text())
    assert manifest["format_version"] == 1
    assert manifest["postgres_dumps"] == 1
    assert manifest["object_count"] == 2
    assert (bundle / "checksums.sha256").is_file()

    verified = subprocess.run(  # noqa: S603 - fixed repository script with synthetic paths
        [str(VERIFY), "--bundle-dir", str(bundle)],
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert verified.returncode == 0, verified.stderr

    (bundle / "minio/fbm-attachments/one.bin").write_bytes(b"tampered")
    rejected = subprocess.run(  # noqa: S603 - fixed repository script with synthetic paths
        [str(VERIFY), "--bundle-dir", str(bundle)],
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert rejected.returncode != 0
    assert "integrity verification failed" in rejected.stderr


@pytest.mark.integration
def test_backup_image_can_verify_a_bundle() -> None:
    image = os.environ.get("FBM_TEST_BACKUP_IMAGE")
    if not image:
        pytest.skip("set FBM_TEST_BACKUP_IMAGE to exercise the built backup image")
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("docker is required to exercise the built backup image")

    cache_dir = PROJECT_ROOT / ".pytest_cache"
    cache_dir.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="backup-image-", dir=cache_dir) as runtime:
        runtime_path = Path(runtime)
        source = _synthetic_source(runtime_path)
        bundle = runtime_path / "bundle"
        subprocess.run(  # noqa: S603 - fixed repository script with synthetic paths
            [str(BACKUP), "--test-source", str(source), "--test-output", str(bundle)],
            cwd=PROJECT_ROOT,
            env=os.environ | {"FBM_BACKUP_TEST_MODE": "1"},
            check=True,
            capture_output=True,
            text=True,
        )

        verified = subprocess.run(  # noqa: S603 - fixed Docker argv and synthetic mount
            [
                docker,
                "run",
                "--rm",
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                "-v",
                f"{bundle}:/bundle:ro",
                image,
                "/opt/fbm/verify-restore.sh",
                "--bundle-dir",
                "/bundle",
            ],
            cwd=PROJECT_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )

    assert verified.returncode == 0, verified.stderr


@pytest.mark.integration
def test_restore_refuses_non_isolated_compose_project_before_any_mutation(tmp_path: Path) -> None:
    env_file = tmp_path / "production.env"
    env_file.write_text("FBM_ENV=production\n")
    result = subprocess.run(  # noqa: S603 - fixed repository script with synthetic paths
        [
            str(RESTORE),
            "--env-file",
            str(env_file),
            "--target-compose-project",
            "fbm-workspace",
            "--backup-id",
            "latest",
        ],
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert "fbm_restore_" in result.stderr
