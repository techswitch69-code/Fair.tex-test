"""Object storage — local disk by default, S3-compatible when configured.

Port of `src/server/storage.ts`: only the storage *key* is persisted in the DB;
the bytes live on disk (or in a bucket). Keys are server-generated and safe.
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .config import settings
from .filetype import is_zip_container, looks_like_office_openxml, sniff_mime  # re-export

MAX_UPLOAD_BYTES = settings.max_upload_bytes

ALLOWED_MIME = {
    "application/pdf", "image/jpeg", "image/png", "image/webp",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
OFFICE_ZIP_MIME = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

_SAFE = re.compile(r"[^a-zA-Z0-9._-]")


@dataclass
class StoredObject:
    body: bytes
    content_type: str


def _active_driver() -> str:
    return "s3" if settings.storage_bucket else "local"


def build_key(application_id: str, file_name: str) -> str:
    safe_name = _SAFE.sub("_", (file_name or "file"))[-120:]
    rand = os.urandom(8).hex()
    return f"applications/{application_id}/{rand}_{safe_name}"


def _local_path(key: str) -> Path:
    root = Path(settings.storage_dir).resolve()
    p = (root / key).resolve()
    # Prevent path traversal outside the storage root.
    if not str(p).startswith(str(root)):
        raise ValueError("Invalid storage key")
    return p


def put_object(key: str, body: bytes, content_type: str) -> dict:
    driver = _active_driver()
    if driver == "s3":
        _s3_put(key, body, content_type)
        return {"driver": "s3"}
    p = _local_path(key)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)
    (p.parent / (p.name + ".type")).write_text(content_type)
    return {"driver": "local"}


def get_object(key: str, driver: str) -> StoredObject:
    if driver == "s3":
        return _s3_get(key)
    p = _local_path(key)
    body = p.read_bytes()
    type_file = p.parent / (p.name + ".type")
    content_type = type_file.read_text().strip() if type_file.exists() else "application/octet-stream"
    return StoredObject(body=body, content_type=content_type)


def delete_object(key: str, driver: str) -> None:
    if driver == "s3":
        _s3_delete(key)
        return
    p = _local_path(key)
    if p.exists():
        p.unlink()
    type_file = p.parent / (p.name + ".type")
    if type_file.exists():
        type_file.unlink()


def sha256(buf: bytes) -> str:
    return hashlib.sha256(buf).hexdigest()


# ── S3 (lazy import so boto3 is optional for local-disk deployments) ──────────

def _s3_client():
    import boto3  # type: ignore

    return boto3.client(
        "s3",
        region_name=settings.storage_region,
        endpoint_url=settings.storage_endpoint or None,
        aws_access_key_id=settings.storage_access_key,
        aws_secret_access_key=settings.storage_secret_key,
    )


def _s3_put(key: str, body: bytes, content_type: str) -> None:
    _s3_client().put_object(Bucket=settings.storage_bucket, Key=key, Body=body, ContentType=content_type)


def _s3_get(key: str) -> StoredObject:
    obj = _s3_client().get_object(Bucket=settings.storage_bucket, Key=key)
    return StoredObject(body=obj["Body"].read(), content_type=obj.get("ContentType", "application/octet-stream"))


def _s3_delete(key: str) -> None:
    _s3_client().delete_object(Bucket=settings.storage_bucket, Key=key)
