"""Storage provider interface.

Answer scripts are student records, so the storage backend is pluggable: a
college can keep them on its own disk, in its own S3-compatible bucket, or in
Supabase Storage. Keys are opaque to callers.
"""
from __future__ import annotations

import abc
import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass
class StoredObject:
    key: str
    size_bytes: int
    checksum_sha256: str
    content_type: str


def compute_checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sanitize_filename(name: str, *, max_length: int = 120) -> str:
    """Make a user-supplied filename safe to use inside a storage key.

    Path separators and traversal sequences are stripped, not escaped: an
    uploaded name must never be able to influence where a file lands.
    """
    base = (name or "file").replace("\\", "/").split("/")[-1]
    base = base.replace("..", "")
    base = _SAFE_NAME.sub("_", base).strip("._") or "file"
    if len(base) > max_length:
        stem, _, ext = base.rpartition(".")
        keep = max_length - (len(ext) + 1) if ext else max_length
        base = (stem[:keep] + "." + ext) if ext else base[:max_length]
    return base


def build_key(
    *,
    college_id: uuid.UUID,
    category: str,
    filename: str,
    examination_id: Optional[uuid.UUID] = None,
    answer_sheet_id: Optional[uuid.UUID] = None,
    page_number: Optional[int] = None,
    variant: Optional[str] = None,
) -> str:
    """Deterministic, tenant-prefixed storage key.

    The college id leads the key so a bucket policy or prefix-scoped
    credential can enforce tenant isolation at the storage layer too.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y/%m")
    parts = [f"colleges/{college_id}", category, stamp]
    if examination_id:
        parts.append(f"exam-{examination_id}")
    if answer_sheet_id:
        parts.append(f"sheet-{answer_sheet_id}")
    if page_number is not None:
        parts.append(f"page-{page_number:04d}")
    if variant:
        parts.append(variant)
    parts.append(f"{uuid.uuid4().hex[:8]}-{sanitize_filename(filename)}")
    return "/".join(parts)


class StorageProvider(abc.ABC):
    name = "base"

    @abc.abstractmethod
    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> StoredObject:
        ...

    @abc.abstractmethod
    def get(self, key: str) -> bytes:
        ...

    @abc.abstractmethod
    def exists(self, key: str) -> bool:
        ...

    @abc.abstractmethod
    def delete(self, key: str) -> None:
        ...

    def signed_url(self, key: str, expires_seconds: int = 900) -> Optional[str]:
        """Direct URL for a client, where the backend supports one."""
        return None
