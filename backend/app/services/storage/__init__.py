"""Storage provider selection."""
from __future__ import annotations

from typing import Dict, Optional, Type

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.storage.base import (
    StorageProvider, StoredObject, build_key, compute_checksum, sanitize_filename,
)
from app.services.storage.local import LocalStorageProvider
from app.services.storage.s3 import S3StorageProvider
from app.services.storage.supabase import SupabaseStorageProvider

logger = get_logger(__name__)

PROVIDERS: Dict[str, Type[StorageProvider]] = {
    "local": LocalStorageProvider,
    "s3": S3StorageProvider,
    "supabase": SupabaseStorageProvider,
}

_instance: Optional[StorageProvider] = None


def get_storage(settings: Optional[Settings] = None) -> StorageProvider:
    global _instance
    if _instance is not None:
        return _instance
    settings = settings or get_settings()
    provider_cls = PROVIDERS.get(settings.STORAGE_PROVIDER)
    if provider_cls is None:
        logger.error(
            "unknown_storage_provider name=%s known=%s - using local",
            settings.STORAGE_PROVIDER, sorted(PROVIDERS),
        )
        provider_cls = LocalStorageProvider
    _instance = provider_cls(settings)
    return _instance


def reset_storage() -> None:
    global _instance
    _instance = None


__all__ = [
    "StorageProvider", "StoredObject", "get_storage", "reset_storage",
    "build_key", "compute_checksum", "sanitize_filename", "PROVIDERS",
]
