"""Operational tables: background jobs, AI usage/cost, audit log."""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String,
    Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.enums import JobStatus
from app.db.types import GUID, JSONB, UTCDateTime


class AIJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Status record for one unit of background work.

    Exists independently of the Celery broker so job state survives a broker
    restart and so the API can report progress without talking to Redis.
    """

    __tablename__ = "ai_jobs"
    __table_args__ = (
        # Idempotency: a given (type, target, dedupe key) enqueues once.
        UniqueConstraint("idempotency_key", name="uq_ai_jobs_idempotency"),
        Index("ix_ai_jobs_college_status", "college_id", "status"),
        Index("ix_ai_jobs_target", "target_type", "target_id"),
    )

    college_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), index=True
    )
    examination_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("examinations.id", ondelete="CASCADE"), index=True
    )
    answer_sheet_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("answer_sheets.id", ondelete="CASCADE"), index=True
    )
    parent_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("ai_jobs.id", ondelete="SET NULL")
    )
    requested_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )

    job_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=JobStatus.QUEUED.value, index=True
    )
    target_type: Mapped[Optional[str]] = mapped_column(String(32))
    target_id: Mapped[Optional[uuid.UUID]] = mapped_column(GUID())
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(255))
    celery_task_id: Mapped[Optional[str]] = mapped_column(String(128), index=True)

    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    progress_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_units: Mapped[Optional[int]] = mapped_column(Integer)
    completed_units: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_units: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    started_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    finished_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer)
    timeout_seconds: Mapped[Optional[int]] = mapped_column(Integer)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)

    error_code: Mapped[Optional[str]] = mapped_column(String(64))
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    result: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class AIUsageLog(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One row per provider API call (Phase 14).

    ``estimated_cost_usd`` is derived from configured per-MTok rates. It is an
    estimate and is labelled as such everywhere it surfaces; it is never
    presented as a billed amount.
    """

    __tablename__ = "ai_usage_logs"
    __table_args__ = (
        CheckConstraint("input_tokens >= 0", name="ck_ai_usage_input_nonneg"),
        CheckConstraint("output_tokens >= 0", name="ck_ai_usage_output_nonneg"),
        Index("ix_ai_usage_college_created", "college_id", "created_at"),
        Index("ix_ai_usage_operation", "operation", "created_at"),
    )

    college_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="SET NULL"), index=True
    )
    examination_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("examinations.id", ondelete="SET NULL"), index=True
    )
    evaluation_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("evaluations.id", ondelete="SET NULL"), index=True
    )
    job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("ai_jobs.id", ondelete="SET NULL")
    )

    operation: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # No default: every writer passes the provider that actually served the
    # call. A default here would quietly attribute spend to the wrong vendor
    # the day a writer forgets.
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    prompt_version: Mapped[Optional[str]] = mapped_column(String(32))
    request_id: Mapped[Optional[str]] = mapped_column(String(128), index=True)

    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    duration_ms: Mapped[Optional[int]] = mapped_column(Integer)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stop_reason: Mapped[Optional[str]] = mapped_column(String(32))
    estimated_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    pricing_basis: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(64))
    error_message: Mapped[Optional[str]] = mapped_column(Text)


class AuditLog(Base, UUIDPrimaryKeyMixin):
    """Immutable audit trail.

    Append-only by construction: no ``updated_at``, and migration 0007 revokes
    UPDATE/DELETE on this table from the application role.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_college_created", "college_id", "created_at"),
        Index("ix_audit_logs_entity", "entity_type", "entity_id"),
        Index("ix_audit_logs_actor", "actor_id", "created_at"),
    )

    college_id: Mapped[Optional[uuid.UUID]] = mapped_column(GUID(), index=True)
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(GUID())
    actor_email: Mapped[Optional[str]] = mapped_column(String(255))
    actor_role: Mapped[Optional[str]] = mapped_column(String(32))

    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[Optional[uuid.UUID]] = mapped_column(GUID())
    summary: Mapped[Optional[str]] = mapped_column(Text)
    before_state: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    after_state: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64))
    user_agent: Mapped[Optional[str]] = mapped_column(String(512))

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, index=True
    )
