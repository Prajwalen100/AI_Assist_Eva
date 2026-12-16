"""Job bookkeeping for background work (Phase 12).

Job state lives in the ``ai_jobs`` table rather than only in the Celery result
backend, so the API can report progress without talking to Redis and so status
survives a broker restart.

Idempotency is by ``idempotency_key``: enqueueing the same unit of work twice
returns the existing job instead of duplicating it, which makes a retried or
double-clicked request safe.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.enums import JobStatus, JobType
from app.db.models import AIJob

logger = get_logger(__name__)


def make_idempotency_key(job_type: JobType, target_id: Any, suffix: str = "") -> str:
    return f"{job_type.value}:{target_id}{(':' + suffix) if suffix else ''}"


def enqueue_job(
    db: Session,
    *,
    job_type: JobType,
    target_type: str,
    target_id: uuid.UUID,
    college_id: Optional[uuid.UUID] = None,
    examination_id: Optional[uuid.UUID] = None,
    answer_sheet_id: Optional[uuid.UUID] = None,
    requested_by: Optional[uuid.UUID] = None,
    parent_job_id: Optional[uuid.UUID] = None,
    payload: Optional[Dict[str, Any]] = None,
    total_units: Optional[int] = None,
    max_attempts: int = 3,
    timeout_seconds: Optional[int] = None,
    idempotency_suffix: str = "",
    reuse_existing: bool = True,
) -> AIJob:
    """Create (or return) the job row for a unit of work."""
    key = make_idempotency_key(job_type, target_id, idempotency_suffix)

    if reuse_existing:
        existing = db.scalars(
            select(AIJob).where(AIJob.idempotency_key == key)
        ).first()
        if existing is not None:
            if existing.status in (
                JobStatus.FAILED.value, JobStatus.TIMED_OUT.value,
                JobStatus.CANCELLED.value,
            ):
                # Allow a failed job to be retried under the same key.
                existing.status = JobStatus.QUEUED.value
                existing.error_code = None
                existing.error_message = None
                existing.next_retry_at = None
                db.flush()
            return existing

    job = AIJob(
        college_id=college_id,
        examination_id=examination_id,
        answer_sheet_id=answer_sheet_id,
        parent_job_id=parent_job_id,
        requested_by=requested_by,
        job_type=job_type.value,
        status=JobStatus.QUEUED.value,
        target_type=target_type,
        target_id=target_id,
        idempotency_key=key,
        max_attempts=max_attempts,
        total_units=total_units,
        timeout_seconds=timeout_seconds,
        payload=payload or {},
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError:
        # Lost a race against a concurrent enqueue; use the winner's row.
        db.rollback()
        existing = db.scalars(select(AIJob).where(AIJob.idempotency_key == key)).first()
        if existing is None:
            raise
        return existing
    return job


def start_job(db: Session, job: AIJob, *, celery_task_id: Optional[str] = None) -> AIJob:
    job.status = JobStatus.RUNNING.value
    job.attempts += 1
    job.started_at = datetime.now(timezone.utc)
    if celery_task_id:
        job.celery_task_id = celery_task_id
    db.flush()
    return job


def progress_job(
    db: Session,
    job: AIJob,
    *,
    completed: Optional[int] = None,
    failed: Optional[int] = None,
    total: Optional[int] = None,
) -> AIJob:
    if total is not None:
        job.total_units = total
    if completed is not None:
        job.completed_units = completed
    if failed is not None:
        job.failed_units = failed
    if job.total_units:
        done = job.completed_units + job.failed_units
        job.progress_percent = min(100, int(100 * done / job.total_units))
    db.flush()
    return job


def finish_job(
    db: Session,
    job: AIJob,
    *,
    status: JobStatus = JobStatus.SUCCEEDED,
    result: Optional[Dict[str, Any]] = None,
    error_code: Optional[str] = None,
    error_message: Optional[str] = None,
) -> AIJob:
    job.status = status.value
    job.finished_at = datetime.now(timezone.utc)
    if job.started_at:
        job.duration_ms = int(
            (job.finished_at - job.started_at).total_seconds() * 1000
        )
    if result is not None:
        job.result = result
    if status is JobStatus.SUCCEEDED:
        job.progress_percent = 100
    job.error_code = error_code
    job.error_message = (error_message or "")[:2000] or None
    db.flush()
    return job


def schedule_retry(
    db: Session, job: AIJob, *, delay_seconds: int, error_code: str, error_message: str
) -> AIJob:
    job.status = JobStatus.RETRYING.value
    job.error_code = error_code
    job.error_message = error_message[:2000]
    job.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
    db.flush()
    return job


def job_status_payload(job: AIJob) -> Dict[str, Any]:
    """Serialised job state for the API and the processing screens."""
    return {
        "job_id": str(job.id),
        "job_type": job.job_type,
        "status": job.status,
        "progress_percent": job.progress_percent,
        "total_units": job.total_units,
        "completed_units": job.completed_units,
        "failed_units": job.failed_units,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "duration_ms": job.duration_ms,
        "error_code": job.error_code,
        "error_message": job.error_message,
        "result": job.result,
        "target_type": job.target_type,
        "target_id": str(job.target_id) if job.target_id else None,
    }
