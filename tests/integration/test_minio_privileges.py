from __future__ import annotations

import os

import boto3
import pytest
from botocore.exceptions import ClientError
from mypy_boto3_s3.client import S3Client

pytestmark = pytest.mark.integration


def _client(access_key_env: str, secret_key_env: str) -> S3Client:
    endpoint = os.environ.get("FBM_TEST_MINIO_ENDPOINT")
    access_key = os.environ.get(access_key_env)
    secret_key = os.environ.get(secret_key_env)
    if not endpoint or not access_key or not secret_key:
        pytest.skip("MinIO integration environment is not configured")
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="us-east-1",
    )


def test_workspace_key_cannot_access_export_bucket() -> None:
    client = _client("FBM_TEST_MINIO_WORKSPACE_ACCESS_KEY", "FBM_TEST_MINIO_WORKSPACE_SECRET_KEY")
    client.put_object(Bucket="fbm-attachments", Key="integration/workspace", Body=b"ok")

    with pytest.raises(ClientError) as denied:
        client.put_object(Bucket="fbm-exports", Key="integration/forbidden", Body=b"no")

    assert denied.value.response["Error"]["Code"] == "AccessDenied"


def test_export_key_cannot_access_attachment_bucket() -> None:
    client = _client("FBM_TEST_MINIO_EXPORT_ACCESS_KEY", "FBM_TEST_MINIO_EXPORT_SECRET_KEY")
    client.put_object(Bucket="fbm-exports", Key="integration/export", Body=b"ok")

    with pytest.raises(ClientError) as denied:
        client.get_object(Bucket="fbm-attachments", Key="integration/workspace")

    assert denied.value.response["Error"]["Code"] == "AccessDenied"


def test_download_key_can_read_but_cannot_write_export_artifacts() -> None:
    exporter = _client("FBM_TEST_MINIO_EXPORT_ACCESS_KEY", "FBM_TEST_MINIO_EXPORT_SECRET_KEY")
    downloader = _client(
        "FBM_TEST_MINIO_DOWNLOAD_ACCESS_KEY", "FBM_TEST_MINIO_DOWNLOAD_SECRET_KEY"
    )
    key = "integration/download-only"
    exporter.put_object(Bucket="fbm-exports", Key=key, Body=b"approved")

    response = downloader.get_object(Bucket="fbm-exports", Key=key)
    assert response["Body"].read() == b"approved"
    with pytest.raises(ClientError) as denied:
        downloader.put_object(Bucket="fbm-exports", Key="integration/forbidden", Body=b"no")

    assert denied.value.response["Error"]["Code"] == "AccessDenied"


def test_backup_key_can_read_both_buckets_but_cannot_write() -> None:
    backup = _client("FBM_TEST_MINIO_BACKUP_ACCESS_KEY", "FBM_TEST_MINIO_BACKUP_SECRET_KEY")

    attachments = backup.list_objects_v2(Bucket="fbm-attachments")
    exports = backup.list_objects_v2(Bucket="fbm-exports")
    assert attachments["ResponseMetadata"]["HTTPStatusCode"] == 200
    assert exports["ResponseMetadata"]["HTTPStatusCode"] == 200
    with pytest.raises(ClientError) as denied:
        backup.put_object(Bucket="fbm-attachments", Key="integration/forbidden", Body=b"no")

    assert denied.value.response["Error"]["Code"] == "AccessDenied"
