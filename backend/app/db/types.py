"""Dialect-portable column types.

Production runs on PostgreSQL and uses native ``UUID`` and ``JSONB``. The test
suite runs with no database server at all (see docs/00-AUDIT.md), so each type
declares a SQLite variant. The Python-side value is identical either way: a
``uuid.UUID`` and a ``dict``/``list`` respectively.
"""
from __future__ import annotations

import uuid
from datetime import timezone
from typing import Any, Optional

from sqlalchemy import CHAR, JSON, DateTime, TypeDecorator
from sqlalchemy.dialects import postgresql


class GUID(TypeDecorator):
    """UUID primary key: native ``uuid`` on PostgreSQL, ``CHAR(36)`` elsewhere."""

    impl = CHAR
    cache_ok = True

    def load_dialect_impl(self, dialect):  # noqa: ANN001
        if dialect.name == "postgresql":
            return dialect.type_descriptor(postgresql.UUID(as_uuid=True))
        return dialect.type_descriptor(CHAR(36))

    def process_bind_param(self, value: Any, dialect) -> Optional[str]:  # noqa: ANN001
        if value is None:
            return None
        if not isinstance(value, uuid.UUID):
            value = uuid.UUID(str(value))
        if dialect.name == "postgresql":
            return value
        return str(value)

    def process_result_value(self, value: Any, dialect) -> Optional[uuid.UUID]:  # noqa: ANN001
        if value is None:
            return None
        if isinstance(value, uuid.UUID):
            return value
        return uuid.UUID(str(value))


class JSONB(TypeDecorator):
    """JSON document: native ``jsonb`` on PostgreSQL, ``JSON`` elsewhere."""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):  # noqa: ANN001
        if dialect.name == "postgresql":
            return dialect.type_descriptor(postgresql.JSONB())
        return dialect.type_descriptor(JSON())


def new_uuid() -> uuid.UUID:
    return uuid.uuid4()


class UTCDateTime(TypeDecorator):
    """Timezone-aware UTC timestamp that stays aware across every dialect.

    PostgreSQL ``timestamptz`` round-trips tzinfo; SQLite does not, and returns
    a naive datetime. Mixing the two blows up on the first subtraction
    (``can't subtract offset-naive and offset-aware datetimes``), which is a
    bug that only shows up on one backend.

    This decorator normalises on the way in and re-attaches UTC on the way out,
    so application code can assume every timestamp it reads is aware.
    """

    impl = DateTime
    cache_ok = True

    def load_dialect_impl(self, dialect):  # noqa: ANN001
        return dialect.type_descriptor(DateTime(timezone=True))

    def process_bind_param(self, value, dialect):  # noqa: ANN001
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value, dialect):  # noqa: ANN001
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
