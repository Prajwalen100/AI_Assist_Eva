"""Supabase Storage provider.

Used when the deployment already has a Supabase project, so the platform
integrates with it rather than standing up parallel infrastructure (Phase 9:
"Do not create a second database").

Implemented over Supabase's REST storage endpoints with ``httpx`` instead of
the ``supabase`` SDK, so it needs no extra dependency.
"""
from __future__ import annotations

from typing import Optional
from urllib.parse import quote

import httpx

from app.core.config import Settings, get_settings
from app.core.errors import NotConfiguredError, NotFoundError, ProviderError
from app.services.storage.base import (
    StorageProvider, StoredObject, compute_checksum,
)


class SupabaseStorageProvider(StorageProvider):
    name = "supabase"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()

    def _require_config(self) -> None:
        if not (self._settings.SUPABASE_URL and self._settings.SUPABASE_SERVICE_ROLE_KEY):
            raise NotConfiguredError(
                "STORAGE_PROVIDER=supabase requires SUPABASE_URL and "
                "SUPABASE_SERVICE_ROLE_KEY",
                details={
                    "required_env": ["SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY"]
                },
            )

    @property
    def _base(self) -> str:
        return f"{str(self._settings.SUPABASE_URL).rstrip('/')}/storage/v1"

    @property
    def _headers(self) -> dict:
        return {
            # The service-role key stays server-side only; it is never sent to
            # the browser.
            "Authorization": f"Bearer {self._settings.SUPABASE_SERVICE_ROLE_KEY}",
            "apikey": str(self._settings.SUPABASE_SERVICE_ROLE_KEY),
        }

    def _object_url(self, key: str) -> str:
        return f"{self._base}/object/{self._settings.STORAGE_BUCKET}/{quote(key)}"

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> StoredObject:
        self._require_config()
        try:
            response = httpx.post(
                self._object_url(key),
                headers={
                    **self._headers,
                    "Content-Type": content_type,
                    "x-upsert": "true",
                },
                content=data,
                timeout=120.0,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Supabase Storage upload failed: {type(exc).__name__}"
            ) from exc
        return StoredObject(
            key=key, size_bytes=len(data),
            checksum_sha256=compute_checksum(data), content_type=content_type,
        )

    def get(self, key: str) -> bytes:
        self._require_config()
        try:
            response = httpx.get(self._object_url(key), headers=self._headers, timeout=120.0)
            if response.status_code == 404:
                raise NotFoundError(f"Stored object not found: {key}")
            response.raise_for_status()
            return response.content
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Supabase Storage download failed: {type(exc).__name__}"
            ) from exc

    def exists(self, key: str) -> bool:
        self._require_config()
        try:
            response = httpx.head(self._object_url(key), headers=self._headers, timeout=30.0)
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    def delete(self, key: str) -> None:
        self._require_config()
        httpx.delete(self._object_url(key), headers=self._headers, timeout=30.0)

    def signed_url(self, key: str, expires_seconds: int = 900) -> Optional[str]:
        self._require_config()
        try:
            response = httpx.post(
                f"{self._base}/object/sign/{self._settings.STORAGE_BUCKET}/{quote(key)}",
                headers={**self._headers, "Content-Type": "application/json"},
                json={"expiresIn": expires_seconds},
                timeout=30.0,
            )
            response.raise_for_status()
            signed = response.json().get("signedURL")
            if not signed:
                return None
            return f"{str(self._settings.SUPABASE_URL).rstrip('/')}/storage/v1{signed}"
        except httpx.HTTPError:
            return None
