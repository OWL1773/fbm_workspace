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
            "AUDIT_READER_DB_PASSWORD": "synthetic-audit-reader-password",
            "READONLY_ADAPTER_DB_PASSWORD": "synthetic-adapter-password",
            "MINIO_BACKUP_ACCESS_KEY": "synthetic-backup-access",
            "MINIO_BACKUP_SECRET_KEY": "synthetic-backup-secret",
            "BACKUP_REPOSITORY_PATH": "/var/lib/fbm/synthetic-backup-repository",
            "REDIS_PASSWORD": "synthetic-redis-password",
            "MINIO_ROOT_USER": "synthetic-minio-user",
            "MINIO_ROOT_PASSWORD": "synthetic-minio-password",
            "MINIO_WORKSPACE_ACCESS_KEY": "synthetic-workspace-access",
            "MINIO_WORKSPACE_SECRET_KEY": "synthetic-workspace-secret",
            "MINIO_EXPORT_ACCESS_KEY": "synthetic-export-access",
            "MINIO_EXPORT_SECRET_KEY": "synthetic-export-secret",
            "MINIO_DOWNLOAD_ACCESS_KEY": "synthetic-download-access",
            "MINIO_DOWNLOAD_SECRET_KEY": "synthetic-download-secret",
            "DJANGO_SECRET_KEY": "synthetic-django-key-with-more-than-32-characters",
            "FIELD_ENCRYPTION_KEY": "synthetic-field-encryption-key",
        }
    )
    result = subprocess.run(  # noqa: S603 - fixed argv through resolved Docker executable
        [
            docker,
            "compose",
            "--profile",
            "ops",
            "-f",
            "compose.yaml",
            "config",
            "--format",
            "json",
        ],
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
        name: service.get("ports", []) for name, service in services.items() if service.get("ports")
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


def test_finance_internal_token_is_file_mounted_only_to_boundary_services() -> None:
    services = _render_compose()["services"]

    for service_name in ("workspace-web", "finance-engine"):
        assert services[service_name]["environment"]["FINANCE_INTERNAL_TOKEN_FILE"] == (
            "/run/secrets/finance_internal_token"
        )
        assert {secret["source"] for secret in services[service_name]["secrets"]} >= {
            "finance_internal_token"
        }
    for service_name in ("mcp-gateway", "security-worker", "export-worker"):
        assert "FINANCE_INTERNAL_TOKEN_FILE" not in services[service_name].get("environment", {})


def test_mcp_internal_token_is_file_mounted_only_to_gateway_boundary() -> None:
    services = _render_compose()["services"]

    for service_name in ("workspace-web", "mcp-gateway"):
        assert services[service_name]["environment"]["MCP_INTERNAL_TOKEN_FILE"] == (
            "/run/secrets/mcp_internal_token"
        )
        assert {secret["source"] for secret in services[service_name]["secrets"]} >= {
            "mcp_internal_token"
        }
    for service_name in (
        "finance-engine",
        "security-worker",
        "query-worker",
        "export-worker",
    ):
        assert "MCP_INTERNAL_TOKEN_FILE" not in services[service_name].get("environment", {})


def test_caddy_hides_internal_api_and_routes_oauth_resource_metadata() -> None:
    caddyfile = (PROJECT_ROOT / "infra/caddy/Caddyfile").read_text()

    assert "@internal path /internal /internal/*" in caddyfile
    assert "respond @internal 404" in caddyfile
    assert "handle /.well-known/oauth-protected-resource*" in caddyfile
    assert "reverse_proxy mcp-gateway:8002" in caddyfile


def test_production_services_never_mount_docker_socket() -> None:
    config = _render_compose()

    for service in config["services"].values():
        mounts = json.dumps(service.get("volumes", []))
        assert "docker.sock" not in mounts


def test_backup_service_has_only_data_network_and_read_only_credentials() -> None:
    services = _render_compose()["services"]
    backup = services["backup"]

    assert set(backup["networks"]) == {"data"}
    assert backup["environment"]["BACKUP_DATABASE_USER"] == "fbm_backup"
    assert "POSTGRES_SUPERUSER_PASSWORD" not in backup["environment"]
    assert "MINIO_ROOT_PASSWORD" not in backup["environment"]
    assert {secret["source"] for secret in backup["secrets"]} == {
        "backup_db_password",
        "restic_password",
    }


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

    for service_name in ("workspace-web", "security-worker", "export-worker"):
        environment = services[service_name]["environment"]
        assert environment["MINIO_ACCESS_KEY"] != root_user
        assert environment["MINIO_SECRET_KEY"] != root_password


def test_file_scanner_has_only_workspace_object_store_and_no_finance_path() -> None:
    config = _render_compose()
    services = config["services"]
    scanner = services["security-worker"]
    workspace = services["workspace-web"]
    exporter = services["export-worker"]

    assert set(scanner["networks"]) == {"data"}
    assert "FINANCE_ENGINE_URL" not in scanner["environment"]
    assert scanner["environment"]["MINIO_ACCESS_KEY"] == workspace["environment"][
        "MINIO_ACCESS_KEY"
    ]
    assert scanner["environment"]["MINIO_ACCESS_KEY"] == exporter["environment"][
        "MINIO_ACCESS_KEY"
    ]
    assert exporter["environment"]["MINIO_EXPORT_ACCESS_KEY"] != workspace["environment"][
        "MINIO_ACCESS_KEY"
    ]
    assert scanner["command"][-1] == "security"


def test_query_worker_has_read_paths_but_no_finance_credentials() -> None:
    services = _render_compose()["services"]
    worker = services["query-worker"]

    assert set(worker["networks"]) == {"data", "sources"}
    assert worker["command"][-1] == "queries"
    assert "FINANCE_ENGINE_URL" not in worker["environment"]
    assert "FINANCE_INTERNAL_TOKEN_FILE" not in worker["environment"]
    targets = {mount["target"] for mount in worker["volumes"]}
    assert "/run/secrets/data-sources" in targets
    assert "sources" not in services["mcp-gateway"]["networks"]


def test_export_download_credentials_are_read_only_and_web_only() -> None:
    services = _render_compose()["services"]
    workspace = services["workspace-web"]["environment"]
    exporter = services["export-worker"]["environment"]

    assert workspace["MINIO_EXPORT_DOWNLOAD_ACCESS_KEY"] != exporter[
        "MINIO_EXPORT_ACCESS_KEY"
    ]
    assert "MINIO_EXPORT_SECRET_KEY" not in workspace
    assert "MINIO_EXPORT_DOWNLOAD_SECRET_KEY" not in exporter


def test_clamav_healthcheck_uses_the_service_tcp_interface() -> None:
    config = _render_compose()
    clamav = config["services"]["clamav"]

    assert clamav["environment"]["CLAMD_CONF_ConcurrentDatabaseReload"] == "no"
    assert "127.0.0.1 3310" in " ".join(clamav["healthcheck"]["test"])
    assert clamav["command"] == ["/bin/sh", "/opt/fbm/run-clamav.sh"]
    assert int(clamav["deploy"]["resources"]["reservations"]["memory"]) >= 3 * 1024**3


def test_object_store_clients_wait_for_private_bucket_provisioning() -> None:
    services = _render_compose()["services"]

    for service_name in ("workspace-web", "security-worker", "export-worker"):
        assert services[service_name]["depends_on"]["minio-init"]["condition"] == (
            "service_completed_successfully"
        )


def test_django_management_services_use_production_settings() -> None:
    services = _render_compose()["services"]

    for service_name in ("workspace-web", "migrate"):
        assert services[service_name]["environment"]["DJANGO_SETTINGS_MODULE"] == (
            "config.settings.production"
        )


def test_workspace_healthcheck_uses_the_configured_tls_origin() -> None:
    workspace = _render_compose()["services"]["workspace-web"]
    health_command = " ".join(workspace["healthcheck"]["test"])

    assert "workspace-web" in workspace["environment"]["FBM_ALLOWED_HOSTS"].split(",")
    assert "FBM_ALLOWED_HOSTS" in health_command
    assert "X-Forwarded-Proto" in health_command


def test_update_healthcheck_uses_the_configured_tls_origin() -> None:
    update_script = (PROJECT_ROOT / "scripts" / "update.sh").read_text()

    assert "FBM_ALLOWED_HOSTS" in update_script
    assert "X-Forwarded-Proto" in update_script


def test_python_service_images_expose_the_shared_security_package() -> None:
    for dockerfile in (
        "services/workspace_web/Dockerfile",
        "services/finance_engine/Dockerfile",
        "services/mcp_gateway/Dockerfile",
    ):
        contents = (PROJECT_ROOT / dockerfile).read_text()
        assert "PYTHONPATH=/app/packages/fbm_common/src" in contents
