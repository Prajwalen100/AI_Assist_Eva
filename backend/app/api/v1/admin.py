"""System administration: AI configuration, usage and cost (Phases 11, 14)."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user, require_teacher, scoped_query,
)
from app.core.config import get_settings
from app.db.models import AIJob, AIUsageLog, AuditLog, College, User
from app.db.session import get_db
from app.services.ai.model_registry import (
    DEEPSEEK_PRICING_AS_OF, PRICING_AS_OF, known_model_ids,
)
from app.services.ai.provider import available_providers, get_ai_client
from app.services.ai.prompts import PROMPT_REGISTRY
from app.services.ocr.registry import get_provider, list_providers
from app.services.reports.excel import render_ai_usage_workbook
from app.services.storage import get_storage

router = APIRouter(tags=["admin"])


@router.get("/admin/ai-configuration")
def ai_configuration(
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    """What the platform is configured to use, and what is missing.

    Reports configuration state only; it never returns a credential value.
    """
    settings = get_settings()
    client = get_ai_client()
    active_ocr = get_provider()
    return {
        # The evaluation provider, whichever one is selected. The key is
        # provider-neutral so the UI does not need a branch per vendor.
        "ai": {
            **client.health(),
            "available_providers": available_providers(),
            "known_models": known_model_ids(client.name),
            "pricing_as_of": (
                DEEPSEEK_PRICING_AS_OF if client.name == "deepseek" else PRICING_AS_OF
            ),
            "input_cost_per_mtok_override": settings.AI_INPUT_COST_PER_MTOK or None,
            "output_cost_per_mtok_override": settings.AI_OUTPUT_COST_PER_MTOK or None,
        },
        "quality_control": {
            "sample_rate": settings.QC_SAMPLE_RATE,
            "low_confidence_threshold": settings.QC_LOW_CONFIDENCE_THRESHOLD,
            "disagreement_mark_threshold": settings.QC_DISAGREEMENT_MARK_THRESHOLD,
        },
        "ocr": {
            "active_provider": active_ocr.name,
            "is_configured": active_ocr.is_configured,
            "active_metadata": active_ocr.get_provider_metadata().to_dict(),
            "fallback_provider": settings.OCR_FALLBACK_PROVIDER,
            "min_confidence": settings.OCR_MIN_CONFIDENCE,
            "render_dpi": settings.OCR_RENDER_DPI,
            "available_providers": [p.to_dict() for p in list_providers()],
        },
        "prompts": PROMPT_REGISTRY,
        "storage": {
            "provider": get_storage().name,
            "bucket": settings.STORAGE_BUCKET,
            "max_upload_mb": settings.MAX_UPLOAD_MB,
            "max_pages_per_sheet": settings.MAX_PAGES_PER_SHEET,
            "allowed_types": settings.allowed_upload_types,
        },
        "workers": {
            "eager_mode": settings.CELERY_TASK_ALWAYS_EAGER,
            "concurrency": settings.CELERY_WORKER_CONCURRENCY,
            "max_retries": settings.CELERY_MAX_RETRIES,
        },
        "environment": settings.APP_ENV,
    }


@router.post("/admin/ai-configuration/verify-model")
def verify_model(
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    """Ask the provider whether the configured model actually exists.

    Separate from startup so a network blip cannot stop the service booting.
    """
    return get_ai_client().verify_model()


@router.get("/admin/ai-usage")
def ai_usage(
    days: int = Query(default=30, ge=1, le=365),
    examination_id: Optional[uuid.UUID] = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    """Token usage and ESTIMATED cost (Phase 14).

    Every figure is labelled an estimate. Phase 14: "Do not expose estimated
    costs as actual billing unless confirmed by usage and pricing data."
    """
    since = datetime.now(timezone.utc) - timedelta(days=days)
    stmt = select(AIUsageLog).where(AIUsageLog.created_at >= since)
    stmt = stmt.where(AIUsageLog.college_id == user.college_id)
    if examination_id:
        stmt = stmt.where(AIUsageLog.examination_id == examination_id)

    rows = list(db.scalars(stmt.order_by(AIUsageLog.created_at.desc())).all())
    providers = sorted({r.provider for r in rows if r.provider})

    by_operation: Dict[str, Dict[str, Any]] = {}
    by_model: Dict[str, Dict[str, Any]] = {}
    by_day: Dict[str, Dict[str, Any]] = {}

    for row in rows:
        for bucket, key in (
            (by_operation, row.operation),
            (by_model, row.model_id),
            (by_day, row.created_at.date().isoformat()),
        ):
            entry = bucket.setdefault(
                key,
                {
                    "calls": 0, "input_tokens": 0, "output_tokens": 0,
                    "cache_read_tokens": 0, "estimated_cost_usd": 0.0,
                    "failures": 0, "retries": 0,
                },
            )
            entry["calls"] += 1
            entry["input_tokens"] += row.input_tokens
            entry["output_tokens"] += row.output_tokens
            entry["cache_read_tokens"] += row.cache_read_tokens
            entry["estimated_cost_usd"] = round(
                entry["estimated_cost_usd"] + row.estimated_cost_usd, 6
            )
            entry["retries"] += row.retry_count
            if not row.success:
                entry["failures"] += 1

    total_cost = round(sum(r.estimated_cost_usd for r in rows), 6)
    total_input = sum(r.input_tokens for r in rows)
    total_cache = sum(r.cache_read_tokens for r in rows)
    evaluations = sum(1 for r in rows if r.operation == "evaluation" and r.success)

    return {
        "period_days": days,
        "since": since.isoformat(),
        "totals": {
            "calls": len(rows),
            "successful_calls": sum(1 for r in rows if r.success),
            "failed_calls": sum(1 for r in rows if not r.success),
            "input_tokens": total_input,
            "output_tokens": sum(r.output_tokens for r in rows),
            "cache_read_tokens": total_cache,
            "cache_hit_ratio": (
                round(total_cache / (total_input + total_cache), 4)
                if (total_input + total_cache) else 0.0
            ),
            "estimated_cost_usd": total_cost,
            "estimated_cost_per_evaluation_usd": (
                round(total_cost / evaluations, 6) if evaluations else None
            ),
            "evaluations_completed": evaluations,
        },
        "by_operation": by_operation,
        "by_model": by_model,
        "by_day": dict(sorted(by_day.items())),
        "pricing_as_of": PRICING_AS_OF,
        # Taken from the rows, not from today's setting: a 30-day window can
        # span a provider switch, and the operator needs to know whose invoice
        # to reconcile against.
        "providers": providers,
        "disclaimer": (
            "Costs are ESTIMATES computed from configured per-million-token "
            "rates and the token counts returned by the API. They are not "
            "billed amounts. Reconcile against the invoice from "
            f"{' / '.join(providers) if providers else 'your AI provider'} "
            "before using these figures for accounting."
        ),
    }


@router.get("/admin/ai-usage/export")
def export_ai_usage(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Response:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    stmt = select(AIUsageLog).where(AIUsageLog.created_at >= since)
    stmt = stmt.where(AIUsageLog.college_id == user.college_id)
    rows = list(db.scalars(stmt.order_by(AIUsageLog.created_at.desc())).all())

    payload = [
        {
            "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            "operation": r.operation,
            "model_id": r.model_id,
            "prompt_version": r.prompt_version,
            "input_tokens": r.input_tokens,
            "output_tokens": r.output_tokens,
            "cache_read_tokens": r.cache_read_tokens,
            "duration_ms": r.duration_ms,
            "retry_count": r.retry_count,
            "success": r.success,
            "estimated_cost_usd": r.estimated_cost_usd,
            "request_id": r.request_id,
        }
        for r in rows
    ]
    totals = {
        "Total calls": len(rows),
        "Successful": sum(1 for r in rows if r.success),
        "Failed": sum(1 for r in rows if not r.success),
        "Input tokens": sum(r.input_tokens for r in rows),
        "Output tokens": sum(r.output_tokens for r in rows),
        "Cache read tokens": sum(r.cache_read_tokens for r in rows),
        "Estimated cost (USD)": round(sum(r.estimated_cost_usd for r in rows), 6),
        "Pricing as of": PRICING_AS_OF,
        "Note": "Estimated costs, not billed amounts.",
        "Providers": ", ".join(sorted({r.provider for r in rows if r.provider})) or "-",
    }
    # The rows may span a provider switch, so the workbook is labelled with the
    # providers that actually served them rather than with today's setting.
    providers = sorted({r.provider for r in rows if r.provider})
    content = render_ai_usage_workbook(
        payload, totals, provider=" / ".join(providers) if providers else None
    )
    return Response(
        content=content,
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={"Content-Disposition": 'attachment; filename="ai-usage.xlsx"'},
    )


@router.get("/admin/jobs")
def list_jobs(
    status: Optional[str] = None,
    job_type: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    """Background job monitor (Phase 12: failed-job management)."""
    from app.workers.jobs import job_status_payload

    stmt = select(AIJob)
    stmt = stmt.where(AIJob.college_id == user.college_id)
    if status:
        stmt = stmt.where(AIJob.status == status)
    if job_type:
        stmt = stmt.where(AIJob.job_type == job_type)
    rows = db.scalars(stmt.order_by(AIJob.created_at.desc()).limit(limit)).all()

    counts_stmt = select(AIJob.status, func.count(AIJob.id)).group_by(AIJob.status)
    counts_stmt = counts_stmt.where(AIJob.college_id == user.college_id)
    counts = {status_value: count for status_value, count in db.execute(counts_stmt).all()}

    return {
        "counts_by_status": counts,
        "jobs": [job_status_payload(j) for j in rows],
    }


@router.get("/admin/audit-log")
def audit_log(
    entity_type: Optional[str] = None,
    action: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    stmt = select(AuditLog)
    stmt = stmt.where(AuditLog.college_id == user.college_id)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    rows = db.scalars(stmt.order_by(AuditLog.created_at.desc()).limit(limit)).all()
    return {
        "entries": [
            {
                "id": str(r.id),
                "created_at": r.created_at.isoformat(),
                "actor_email": r.actor_email,
                "actor_role": r.actor_role,
                "action": r.action,
                "entity_type": r.entity_type,
                "entity_id": str(r.entity_id) if r.entity_id else None,
                "summary": r.summary,
                "ip_address": r.ip_address,
            }
            for r in rows
        ]
    }


@router.get("/admin/dashboard")
def admin_dashboard(
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    """System-wide counters for the administration screen."""
    from app.db.models import (
        AnswerSheet, Department, Evaluation, Examination, Student, Subject,
    )

    def _count(model) -> int:
        stmt = select(func.count(model.id))
        if hasattr(model, "college_id"):
            stmt = stmt.where(model.college_id == user.college_id)
        return db.scalar(stmt) or 0

    flagged_stmt = select(func.count(Evaluation.id)).where(
        Evaluation.is_current.is_(True),
        Evaluation.manual_review_required.is_(True),
    )
    flagged_stmt = flagged_stmt.where(Evaluation.college_id == user.college_id)

    return {
        # One college per account, always.
        "colleges": 1,
        "departments": _count(Department),
        "subjects": _count(Subject),
        "students": _count(Student),
        "users": _count(User),
        "examinations": _count(Examination),
        "answer_sheets": _count(AnswerSheet),
        "evaluations": _count(Evaluation),
        "flagged_for_review": db.scalar(flagged_stmt) or 0,
    }
