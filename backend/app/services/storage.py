"""MinIO / S3-compatible object storage helpers."""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

import boto3
from botocore.client import BaseClient
from botocore.exceptions import ClientError

from app.core.config import get_settings

logger = logging.getLogger(__name__)


@lru_cache
def _client() -> BaseClient:
    settings = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name="us-east-1",
    )


def ensure_bucket() -> None:
    settings = get_settings()
    client = _client()
    try:
        client.head_bucket(Bucket=settings.s3_bucket)
    except ClientError:
        try:
            client.create_bucket(Bucket=settings.s3_bucket)
        except ClientError:
            logger.exception("Failed to ensure bucket %s", settings.s3_bucket)


def put_bytes(
    key: str,
    data: bytes,
    *,
    content_type: str | None = None,
    metadata: dict[str, str] | None = None,
) -> str:
    """Upload bytes; return storage_ref (s3://bucket/key)."""
    settings = get_settings()
    ensure_bucket()
    extra: dict[str, Any] = {}
    if content_type:
        extra["ContentType"] = content_type
    if metadata:
        extra["Metadata"] = metadata
    _client().put_object(Bucket=settings.s3_bucket, Key=key, Body=data, **extra)
    return f"s3://{settings.s3_bucket}/{key}"


def get_bytes(key: str) -> bytes:
    settings = get_settings()
    # allow storage_ref form
    if key.startswith("s3://"):
        # s3://bucket/path
        without = key[len("s3://") :]
        bucket, _, path = without.partition("/")
        resp = _client().get_object(Bucket=bucket, Key=path)
    else:
        resp = _client().get_object(Bucket=settings.s3_bucket, Key=key)
    return resp["Body"].read()


def delete_ref(key: str) -> None:
    """Delete one object. Missing keys are ignored."""
    settings = get_settings()
    if key.startswith("s3://"):
        without = key[len("s3://") :]
        bucket, _, path = without.partition("/")
    else:
        bucket, path = settings.s3_bucket, key
    if not path:
        return
    try:
        _client().delete_object(Bucket=bucket, Key=path)
    except ClientError:
        logger.exception("Failed to delete %s", key)
