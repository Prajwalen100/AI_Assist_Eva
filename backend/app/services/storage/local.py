"""Local filesystem storage.

The default, so the platform runs with no cloud account. Not suitable for a
multi-replica production deployment - the startup check warns about exactly
that when APP_ENV=production.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError
from app.services.storage.base import (
    StorageProvider, StoredObject, compute_checksum,
)


class LocalStorageProvider(StorageProvider):
    name = "local"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        settings = settings or get_settings()
        self.root = Path(settings.STORAGE_LOCAL_ROOT).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        # Resolve and confirm containment: a crafted key must not escape root.
        candidate = (self.root / key).resolve()
        if not str(candidate).startswith(str(self.root) + os.sep):
            raise ValueError(f"storage key escapes the storage root: {key!r}")
        return candidate

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> StoredObject:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temporary file then rename, so a crash cannot leave a
        # half-written answer sheet that looks complete.
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(path)
        return StoredObject(
            key=key,
            size_bytes=len(data),
            checksum_sha256=compute_checksum(data),
            content_type=content_type,
        )

    def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise NotFoundError(f"Stored object not found: {key}")
        return path.read_bytes()

    def exists(self, key: str) -> bool:
        try:
            return self._path(key).is_file()
        except ValueError:
            return False

    def delete(self, key: str) -> None:
        path = self._path(key)
        if path.is_file():
            path.unlink()
