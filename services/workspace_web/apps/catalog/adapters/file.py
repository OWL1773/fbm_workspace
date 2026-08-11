from __future__ import annotations

import csv
import io
import json
from collections.abc import Mapping
from typing import Any, Protocol, cast

import boto3

from ..query_schema import QueryPlan, QueryResult
from .base import AdapterResultInvalid, AdapterUnavailable
from .mock import execute_rows


class S3Reader(Protocol):
    def get_object(self, **kwargs: str) -> dict[str, Any]: ...


class FileAdapter:
    def __init__(self, config: Mapping[str, object], *, s3_client: S3Reader) -> None:
        bucket = config.get("bucket")
        object_key = config.get("object_key")
        file_format = config.get("format")
        if (
            not isinstance(bucket, str)
            or not bucket
            or not isinstance(object_key, str)
            or not object_key
            or file_format not in {"csv", "jsonl"}
        ):
            raise AdapterUnavailable("file dataset is not configured")
        self._bucket = bucket
        self._object_key = object_key
        self._format = file_format
        self._s3 = s3_client

    def execute(self, plan: QueryPlan) -> QueryResult:
        try:
            response = self._s3.get_object(Bucket=self._bucket, Key=self._object_key)
            content = response["Body"].read(plan.byte_limit * 10 + 1)
        except Exception as exc:
            raise AdapterUnavailable("file dataset unavailable") from exc
        if len(content) > plan.byte_limit * 10:
            raise AdapterResultInvalid("file dataset exceeds the query processing cap")
        try:
            text = content.decode("utf-8-sig")
            if self._format == "csv":
                rows: list[dict[str, object]] = [
                    dict(row) for row in csv.DictReader(io.StringIO(text))
                ]
            else:
                rows = []
                for line in text.splitlines():
                    value = json.loads(line)
                    if not isinstance(value, dict):
                        raise AdapterResultInvalid("JSONL row must be an object")
                    rows.append(value)
        except (UnicodeDecodeError, csv.Error, json.JSONDecodeError) as exc:
            raise AdapterResultInvalid("file dataset cannot be parsed") from exc
        return execute_rows(rows, plan)


def default_s3_client() -> S3Reader:
    from django.conf import settings

    return cast(
        S3Reader,
        boto3.client(
            "s3",
            endpoint_url=settings.MINIO_ENDPOINT,
            aws_access_key_id=settings.MINIO_ACCESS_KEY,
            aws_secret_access_key=settings.MINIO_SECRET_KEY,
        ),
    )
