from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol

import boto3
from django.conf import settings


class ExportStore(Protocol):
    def put(self, key: str, content: bytes, content_type: str) -> None: ...

    def delete(self, key: str) -> None: ...


class DownloadStore(Protocol):
    def chunks(self, key: str) -> Iterator[bytes]: ...


class MinioExportStore:
    def __init__(self) -> None:
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.MINIO_ENDPOINT,
            aws_access_key_id=settings.MINIO_EXPORT_ACCESS_KEY,
            aws_secret_access_key=settings.MINIO_EXPORT_SECRET_KEY,
        )

    def put(self, key: str, content: bytes, content_type: str) -> None:
        self._client.put_object(
            Bucket=settings.MINIO_EXPORTS_BUCKET,
            Key=key,
            Body=content,
            ContentType=content_type,
        )

    def delete(self, key: str) -> None:
        self._client.delete_object(Bucket=settings.MINIO_EXPORTS_BUCKET, Key=key)


class MinioDownloadStore:
    def __init__(self) -> None:
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.MINIO_ENDPOINT,
            aws_access_key_id=settings.MINIO_EXPORT_DOWNLOAD_ACCESS_KEY,
            aws_secret_access_key=settings.MINIO_EXPORT_DOWNLOAD_SECRET_KEY,
        )

    def chunks(self, key: str) -> Iterator[bytes]:
        response = self._client.get_object(Bucket=settings.MINIO_EXPORTS_BUCKET, Key=key)
        body = response["Body"]
        iterator: Iterator[bytes] = body.iter_chunks(chunk_size=64 * 1024)
        yield from iterator
