"""Background pipeline tasks (Phase 12).

Each stage is an independent, idempotent task with its own retry policy. The
chain is:

    process_answer_sheet_task
      -> convert (rasterise)        [pdf_conversion]
      -> preprocess + OCR per page  [image_preprocess, ocr]
      -> segment into answers       [segmentation]
      -> evaluate per answer        [evaluation] (+ quality_check)
      -> aggregate totals           [score_aggregation]

Nothing here raises into an HTTP request: the API enqueues and returns a job
id. Failures are recorded on ``ai_jobs`` and surface in the processing screen.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import AINotConfiguredError, AppError
from app.core.logging import get_logger, log_event
from app.db.enums import JobStatus, JobType, SheetStatus
from app.db.models import AnswerPage, AnswerSheet, Evaluation, Question, StudentAnswer
from app.db.session import session_scope
from app.services.ai.evaluator import evaluate_answer
from app.services.exam.answer_sheet_service import (
    materialise_pages, run_ocr_for_page, segment_sheet,
)
from app.services.exam.scoring import refresh_sheet_total
from app.workers.celery_app import celery_app
from app.workers.jobs import (
    enqueue_job, finish_job, job_status_payload, progress_job, start_job,
)

logger = get_logger(__name__)

#: Errors that a retry can plausibly fix. Anything else fails fast rather than
#: burning the retry budget on a permanent problem (a bad rubric, say).
_RETRYABLE = (
    "RateLimitError", "InternalServerError", "OverloadedError",
    "APITimeoutError", "APIConnectionError", "ServiceUnavailableError",
    "PROVIDER_ERROR", "OCR_PROVIDER_ERROR",
)


def _retry_delay(attempt: int) -> int:
    settings = get_settings()
    return min(settings.CELERY_RETRY_BACKOFF_SECONDS * (2 ** max(attempt - 1, 0)), 600)


@celery_app.task(bind=True, name="app.workers.tasks.pipeline.convert_sheet_task", max_retries=3)
def convert_sheet_task(self, answer_sheet_id: str, job_id: Optional[str] = None) -> Dict[str, Any]:
    """Rasterise an uploaded PDF/image into ``answer_pages`` rows."""
    from app.db.models import AIJob

    with session_scope() as db:
        sheet = db.get(AnswerSheet, uuid.UUID(answer_sheet_id))
        if sheet is None:
            return {"status": "missing", "answer_sheet_id": answer_sheet_id}
        job = db.get(AIJob, uuid.UUID(job_id)) if job_id else None
        if job is not None:
            start_job(db, job, celery_task_id=self.request.id)
        try:
            sheet.status = SheetStatus.CONVERTING.value
            db.flush()
            pages = materialise_pages(db, sheet)
            result = {"pages": len(pages), "answer_sheet_id": answer_sheet_id}
            if job is not None:
                finish_job(db, job, result=result)
            return result
        except Exception as exc:  # noqa: BLE001
            return _handle_failure(db, job, sheet, exc, self, stage="pdf_conversion")


@celery_app.task(bind=True, name="app.workers.tasks.pipeline.ocr_page_task", max_retries=3)
def ocr_page_task(
    self, answer_page_id: str, job_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Preprocess and OCR one page."""
    from app.db.models import AIJob

    with session_scope() as db:
        page = db.get(AnswerPage, uuid.UUID(answer_page_id))
        if page is None:
            return {"status": "missing", "answer_page_id": answer_page_id}
        job = db.get(AIJob, uuid.UUID(job_id)) if job_id else None
        if job is not None:
            start_job(db, job, celery_task_id=self.request.id)

        sheet = db.get(AnswerSheet, page.answer_sheet_id)
        expected = [
            q.question_number
            for q in db.scalars(
                select(Question)
                .where(
                    Question.examination_id == sheet.examination_id,
                    Question.parent_question_id.is_(None),
                )
                .order_by(Question.display_order)
            ).all()
        ] if sheet else []

        try:
            result = run_ocr_for_page(db, page, expected_question_numbers=expected)
            payload = {
                "answer_page_id": answer_page_id,
                "ocr_status": page.ocr_status,
                "confidence": page.ocr_confidence,
                "provider": page.ocr_provider,
                "regions": len(page.ocr_regions or []),
            }
            if job is not None:
                # An unconfigured provider is not a job failure: the job did
                # exactly what it could, and the sheet is routed to manual
                # transcription. Marking it failed would hide that distinction.
                finish_job(db, job, result=payload)
            return payload
        except Exception as exc:  # noqa: BLE001
            return _handle_failure(db, job, None, exc, self, stage="ocr")


@celery_app.task(bind=True, name="app.workers.tasks.pipeline.segment_sheet_task", max_retries=2)
def segment_sheet_task(
    self, answer_sheet_id: str, job_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Map recognised text onto the examination's questions."""
    from app.db.models import AIJob

    with session_scope() as db:
        sheet = db.get(AnswerSheet, uuid.UUID(answer_sheet_id))
        if sheet is None:
            return {"status": "missing"}
        job = db.get(AIJob, uuid.UUID(job_id)) if job_id else None
        if job is not None:
            start_job(db, job, celery_task_id=self.request.id)
        try:
            answers = segment_sheet(db, sheet)
            payload = {
                "answers_created": len(answers),
                "sheet_status": sheet.status,
                "progress": sheet.progress,
            }
            if job is not None:
                finish_job(db, job, result=payload)
            return payload
        except Exception as exc:  # noqa: BLE001
            return _handle_failure(db, job, sheet, exc, self, stage="segmentation")


@celery_app.task(bind=True, name="app.workers.tasks.pipeline.evaluate_answer_task", max_retries=3)
def evaluate_answer_task(
    self,
    student_answer_id: str,
    job_id: Optional[str] = None,
    requested_by: Optional[str] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """Evaluate one answer. One answer per task, per Phase 5."""
    from app.db.models import AIJob

    with session_scope() as db:
        answer = db.get(StudentAnswer, uuid.UUID(student_answer_id))
        if answer is None:
            return {"status": "missing"}
        job = db.get(AIJob, uuid.UUID(job_id)) if job_id else None
        if job is not None:
            start_job(db, job, celery_task_id=self.request.id)

        if not force:
            # Idempotency: never pay twice for the same answer.
            existing = db.scalars(
                select(Evaluation).where(
                    Evaluation.student_answer_id == answer.id,
                    Evaluation.is_current.is_(True),
                )
            ).first()
            if existing is not None and existing.status in (
                "completed", "needs_manual_review", "qc_flagged",
            ):
                payload = {
                    "skipped": True,
                    "reason": "an evaluation already exists for this answer",
                    "evaluation_id": str(existing.id),
                }
                if job is not None:
                    finish_job(db, job, status=JobStatus.SKIPPED, result=payload)
                return payload

        try:
            evaluation = evaluate_answer(
                db,
                answer,
                requested_by=uuid.UUID(requested_by) if requested_by else None,
                job_id=job.id if job else None,
            )
            payload = {
                "evaluation_id": str(evaluation.id),
                "status": evaluation.status,
                "awarded_marks": evaluation.awarded_marks,
                "maximum_marks": evaluation.maximum_marks,
                "manual_review_required": evaluation.manual_review_required,
                "qc_performed": evaluation.qc_performed,
            }
            if job is not None:
                finish_job(db, job, result=payload)
            return payload
        except AINotConfiguredError as exc:
            # A deployment fault, not a transient one: do not retry.
            payload = {"error": exc.code, "message": exc.message}
            if job is not None:
                finish_job(
                    db, job, status=JobStatus.FAILED,
                    error_code=exc.code, error_message=exc.message, result=payload,
                )
            return payload
        except Exception as exc:  # noqa: BLE001
            return _handle_failure(db, job, None, exc, self, stage="evaluation")


@celery_app.task(bind=True, name="app.workers.tasks.pipeline.aggregate_sheet_task", max_retries=2)
def aggregate_sheet_task(
    self, answer_sheet_id: str, job_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Recompute a sheet's totals and advance its status."""
    from app.db.models import AIJob

    with session_scope() as db:
        sheet = db.get(AnswerSheet, uuid.UUID(answer_sheet_id))
        if sheet is None:
            return {"status": "missing"}
        job = db.get(AIJob, uuid.UUID(job_id)) if job_id else None
        if job is not None:
            start_job(db, job, celery_task_id=self.request.id)
        totals = refresh_sheet_total(db, sheet)
        payload = {
            "total_awarded": totals.total_awarded,
            "total_maximum": totals.total_maximum,
            "percentage": totals.percentage,
            "pending_questions": totals.pending_questions,
            "needs_review_questions": totals.needs_review_questions,
            "sheet_status": sheet.status,
        }
        if job is not None:
            finish_job(db, job, result=payload)
        return payload


@celery_app.task(bind=True, name="app.workers.tasks.pipeline.process_answer_sheet_task")
def process_answer_sheet_task(
    self,
    answer_sheet_id: str,
    requested_by: Optional[str] = None,
    evaluate: bool = True,
) -> Dict[str, Any]:
    """Drive one answer sheet through the whole pipeline.

    Stages run in sequence because each depends on the last. Within the OCR and
    evaluation stages the units are independent, so a production deployment
    scales by running more workers rather than by parallelising inside a task.
    """
    from app.db.models import AIJob

    sheet_uuid = uuid.UUID(answer_sheet_id)
    stages: List[Dict[str, Any]] = []

    with session_scope() as db:
        sheet = db.get(AnswerSheet, sheet_uuid)
        if sheet is None:
            return {"status": "missing", "answer_sheet_id": answer_sheet_id}
        parent = enqueue_job(
            db,
            job_type=JobType.PDF_CONVERSION,
            target_type="answer_sheet",
            target_id=sheet.id,
            college_id=sheet.college_id,
            examination_id=sheet.examination_id,
            answer_sheet_id=sheet.id,
            requested_by=uuid.UUID(requested_by) if requested_by else None,
            payload={"pipeline": "full", "evaluate": evaluate},
            idempotency_suffix="pipeline",
        )
        parent_id = str(parent.id)
        sheet.status = SheetStatus.QUEUED.value
        start_job(db, parent, celery_task_id=self.request.id)

    stages.append(convert_sheet_task.run(answer_sheet_id))

    # ---- OCR every page -------------------------------------------------
    with session_scope() as db:
        page_ids = [
            str(p.id)
            for p in db.scalars(
                select(AnswerPage)
                .where(AnswerPage.answer_sheet_id == sheet_uuid)
                .order_by(AnswerPage.page_number)
            ).all()
        ]
        sheet = db.get(AnswerSheet, sheet_uuid)
        if sheet is not None:
            sheet.status = SheetStatus.OCR_RUNNING.value
        parent = db.get(AIJob, uuid.UUID(parent_id))
        if parent is not None:
            progress_job(db, parent, total=len(page_ids) or 1, completed=0)

    ocr_results = []
    for index, page_id in enumerate(page_ids, start=1):
        ocr_results.append(ocr_page_task.run(page_id))
        with session_scope() as db:
            parent = db.get(AIJob, uuid.UUID(parent_id))
            if parent is not None:
                progress_job(db, parent, completed=index)
    stages.append({"ocr_pages": len(ocr_results)})

    # ---- Segment --------------------------------------------------------
    stages.append(segment_sheet_task.run(answer_sheet_id))

    # ---- Evaluate -------------------------------------------------------
    evaluated = 0
    skipped: List[str] = []
    if evaluate:
        with session_scope() as db:
            sheet = db.get(AnswerSheet, sheet_uuid)
            answer_ids = [
                str(a.id)
                for a in db.scalars(
                    select(StudentAnswer).where(
                        StudentAnswer.answer_sheet_id == sheet_uuid
                    )
                ).all()
            ]
            # segment_sheet_task sets OCR_REVIEW when OCR was unavailable or
            # an answer could not be mapped to a question. Overwriting it with
            # EVALUATING would tell the teacher work is under way when in fact
            # the sheet is waiting for a human to transcribe it.
            awaiting_human = (
                sheet is not None
                and sheet.status == SheetStatus.OCR_REVIEW.value
            )
            if sheet is not None and not awaiting_human:
                sheet.status = SheetStatus.EVALUATING.value

        for answer_id in answer_ids:
            outcome = evaluate_answer_task.run(
                answer_id, requested_by=requested_by
            )
            if outcome.get("skipped"):
                skipped.append(answer_id)
            elif outcome.get("error"):
                skipped.append(answer_id)
            else:
                evaluated += 1
        stages.append({"evaluated": evaluated, "skipped": len(skipped)})

        # Nothing could be evaluated - typically no OCR text to grade, or the
        # AI is not configured. Leaving the sheet in EVALUATING would show a
        # spinner for a job that is not running and never will be, so it goes
        # to the state that describes what is actually needed: a human.
        if answer_ids and evaluated == 0:
            with session_scope() as db:
                sheet = db.get(AnswerSheet, sheet_uuid)
                if sheet is not None and sheet.status in (
                    SheetStatus.EVALUATING.value,
                    SheetStatus.OCR_REVIEW.value,
                    SheetStatus.SEGMENTED.value,
                ):
                    sheet.status = SheetStatus.OCR_REVIEW.value
                    sheet.progress = {
                        **(sheet.progress or {}),
                        "stage": "awaiting_human_review",
                        "reason": (
                            "No answer could be evaluated automatically. "
                            "Transcribe or correct the text, then re-run "
                            "evaluation."
                        ),
                    }

    totals = aggregate_sheet_task.run(answer_sheet_id)
    stages.append(totals)

    with session_scope() as db:
        parent = db.get(AIJob, uuid.UUID(parent_id))
        if parent is not None:
            finish_job(
                db, parent,
                result={
                    "stages": stages,
                    "pages": len(page_ids),
                    "evaluated": evaluated,
                    "skipped": len(skipped),
                },
            )

    log_event(
        logger, "answer_sheet_pipeline_complete",
        sheet=answer_sheet_id, pages=len(page_ids), evaluated=evaluated,
        skipped=len(skipped),
    )
    return {
        "answer_sheet_id": answer_sheet_id,
        "job_id": parent_id,
        "pages": len(page_ids),
        "evaluated": evaluated,
        "skipped": len(skipped),
        "totals": totals,
        "stages": stages,
    }


@celery_app.task(bind=True, name="app.workers.tasks.pipeline.process_examination_batch_task")
def process_examination_batch_task(
    self,
    examination_id: str,
    requested_by: Optional[str] = None,
    evaluate: bool = True,
) -> Dict[str, Any]:
    """Process every unprocessed sheet in an examination (bulk upload)."""
    with session_scope() as db:
        sheet_ids = [
            str(s.id)
            for s in db.scalars(
                select(AnswerSheet).where(
                    AnswerSheet.examination_id == uuid.UUID(examination_id),
                    AnswerSheet.status.in_(
                        [
                            SheetStatus.UPLOADED.value,
                            SheetStatus.QUEUED.value,
                            SheetStatus.FAILED.value,
                        ]
                    ),
                )
            ).all()
        ]

    results = []
    for sheet_id in sheet_ids:
        # Dispatched rather than run inline so a real deployment spreads these
        # across workers; in eager mode .delay() executes inline anyway.
        results.append(
            process_answer_sheet_task.delay(
                sheet_id, requested_by=requested_by, evaluate=evaluate
            ).id
        )
    return {
        "examination_id": examination_id,
        "sheets_dispatched": len(sheet_ids),
        "task_ids": results,
    }


def _handle_failure(db, job, sheet, exc: Exception, task, *, stage: str) -> Dict[str, Any]:
    """Shared failure path: record, decide whether to retry, never raise up."""
    code = getattr(exc, "code", None) or type(exc).__name__
    message = getattr(exc, "message", None) or str(exc)
    retryable = code in _RETRYABLE or type(exc).__name__ in _RETRYABLE
    attempt = (job.attempts if job else task.request.retries + 1) or 1

    logger.error(
        "pipeline_stage_failed stage=%s code=%s retryable=%s attempt=%s",
        stage, code, retryable, attempt,
    )

    if sheet is not None and not retryable:
        sheet.status = SheetStatus.FAILED.value
        sheet.processing_error = f"{stage}: {message}"[:2000]

    if job is not None:
        if retryable and attempt < job.max_attempts:
            from app.workers.jobs import schedule_retry

            delay = _retry_delay(attempt)
            schedule_retry(
                db, job, delay_seconds=delay, error_code=code, error_message=message
            )
            db.commit()
            raise task.retry(exc=exc, countdown=delay)
        finish_job(
            db, job, status=JobStatus.FAILED, error_code=code, error_message=message,
        )
    return {"error": code, "message": message, "stage": stage, "retryable": retryable}
