from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _render_compose() -> dict[str, Any]:
    docker = shutil.which("docker")
    if docker is None:
        raise RuntimeError("docker executable is required for Compose topology tests")

    environment = os.environ.copy()
    environment.update(
        {
            "POSTGRES_SUPERUSER_PASSWORD": "synthetic-root-password",
            "MIGRATOR_DB_PASSWORD": "synthetic-migrator-password",
            "WORKSPACE_DB_PASSWORD": "synthetic-workspace-password",
            "FINANCE_DB_PASSWORD": "synthetic-finance-password",
            "AUDIT_WRITER_DB_PASSWORD": "synthetic-audit-password",
            "READONLY_ADAPTER_DB_PASSWORD": "synthetic-adapter-password",
            "REDIS_PASSWORD": "synthetic-redis-password",
            "MINIO_ROOT_USER": "synthetic-minio-user",
            "MINIO_ROOT_PASSWORD": "synthetic-minio-password",
            "MINIO_WORKSPACE_ACCESS_KEY": "synthetic-workspace-access",
            "MINIO_WORKSPACE_SECRET_KEY": "synthetic-workspace-secret",
            "MINIO_EXPORT_ACCESS_KEY": "synthetic-export-access",
            "MINIO_EXPORT_SECRET_KEY": "synthetic-export-secret",
            "DJANGO_SECRET_KEY": "synthetic-django-key-with-more-than-32-characters",
        }
    )
    result = subprocess.run(  # noqa: S603 - fixed argv through resolved Docker executable
        [docker, "compose", "-f", "compose.yaml", "config", "--format", "json"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        env=environment,
        text=True,
    )
    return cast(dict[str, Any], json.loads(result.stdout))


def test_only_caddy_publishes_production_ports() -> None:
    config = _render_compose()
    services = config["services"]

    published = {
        name: service.get("ports", [])
        for name, service in services.items()
        if service.get("ports")
    }

    assert set(published) == {"caddy"}
    assert {entry["published"] for entry in published["caddy"]} == {"443", "8443"}


def test_mcp_has_no_data_or_finance_network_path() -> None:
    config = _render_compose()
    services = config["services"]

    assert set(services["mcp-gateway"]["networks"]) == {"app"}
    assert set(services["finance-engine"]["networks"]) == {"data", "finance"}
    assert "data" not in services["caddy"]["networks"]
    assert "finance" not in services["mcp-gateway"]["networks"]


def test_production_services_never_mount_docker_socket() -> None:
    config = _render_compose()

    for service in config["services"].values():
        mounts = json.dumps(service.get("volumes", []))
        assert "docker.sock" not in mounts


def test_postgres_18_volume_uses_cluster_parent_directory() -> None:
    config = _render_compose()
    postgres_mounts = config["services"]["postgres"]["volumes"]

    targets = {mount["target"] for mount in postgres_mounts}
    assert "/var/lib/postgresql" in targets
    assert "/var/lib/postgresql/data" not in targets


def test_application_services_never_receive_minio_root_credentials() -> None:
    config = _render_compose()
    services = config["services"]
    root_user = services["minio"]["environment"]["MINIO_ROOT_USER"]
    root_password = services["minio"]["environment"]["MINIO_ROOT_PASSWORD"]

    for service_name in ("workspace-web", "export-worker"):
        environment = services[service_name]["environment"]
        assert environment["MINIO_ACCESS_KEY"] != root_user
        assert environment["MINIO_SECRET_KEY"] != root_password
