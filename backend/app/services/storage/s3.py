"""S3-compatible object storage (AWS S3, MinIO, Wasabi, Backblaze B2).

``boto3`` is an optional dependency; without it this provider reports the
problem through :class:`NotConfiguredError` rather than failing at import and
taking down the whole API.
"""
from __future__ import annotations

from typing import Optional

from app.core.config import Settings, get_settings
from app.core.errors import NotConfiguredError, NotFoundError, ProviderError
from app.services.storage.base import (
    StorageProvider, StoredObject, compute_checksum,
)


class S3StorageProvider(StorageProvider):
    name = "s3"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()
        self._client = None

    def _get_client(self):
        if self._client is not None:
            return self._client
        try:
            import boto3
        except ImportError as exc:
            raise NotConfiguredError(
                "STORAGE_PROVIDER=s3 requires boto3. Install it with: "
                "pip install boto3",
                details={"missing_package": "boto3"},
            ) from exc
        if not (self._settings.STORAGE_ACCESS_KEY and self._settings.STORAGE_SECRET_KEY):
            raise NotConfiguredError(
                "STORAGE_PROVIDER=s3 requires STORAGE_ACCESS_KEY and "
                "STORAGE_SECRET_KEY",
                details={"required_env": ["STORAGE_ACCESS_KEY", "STORAGE_SECRET_KEY"]},
            )
        self._client = boto3.client(
            "s3",
            aws_access_key_id=self._settings.STORAGE_ACCESS_KEY,
            aws_secret_access_key=self._settings.STORAGE_SECRET_KEY,
            region_name=self._settings.STORAGE_REGION,
            endpoint_url=self._settings.STORAGE_ENDPOINT_URL,
        )
        return self._client

    @property
    def bucket(self) -> str:
        return self._settings.STORAGE_BUCKET

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> StoredObject:
        client = self._get_client()
        try:
            client.put_object(
                Bucket=self.bucket, Key=key, Body=data, ContentType=content_type,
                # Answer scripts are student records; encrypt at rest.
                ServerSideEncryption="AES256",
            )
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"S3 upload failed: {type(exc).__name__}") from exc
        return StoredObject(
            key=key, size_bytes=len(data),
            checksum_sha256=compute_checksum(data), content_type=content_type,
        )

    def get(self, key: str) -> bytes:
        client = self._get_client()
        try:
            return client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except client.exceptions.NoSuchKey as exc:
            raise NotFoundError(f"Stored object not found: {key}") from exc
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"S3 download failed: {type(exc).__name__}") from exc

    def exists(self, key: str) -> bool:
        client = self._get_client()
        try:
            client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:  # noqa: BLE001
            return False

    def delete(self, key: str) -> None:
        self._get_client().delete_object(Bucket=self.bucket, Key=key)

    def signed_url(self, key: str, expires_seconds: int = 900) -> Optional[str]:
        try:
            return self._get_client().generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": key},
                ExpiresIn=expires_seconds,
            )
        except Exception:  # noqa: BLE001
            return None
