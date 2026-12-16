"""Declarative base and shared mixins."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.db.types import GUID, UTCDateTime, new_uuid


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=new_uuid)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )


class TenantMixin:
    """Every tenant-scoped table carries ``college_id``.

    This is the application-layer half of tenant isolation; the other half is
    the PostgreSQL RLS policy in migrations/0007_rls_policies.sql.
    """

    @staticmethod
    def _college_fk() -> Mapped[uuid.UUID]:
        return mapped_column(
            GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
        )
