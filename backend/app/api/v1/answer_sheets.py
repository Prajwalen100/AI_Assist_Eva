"""Answer-sheet upload, processing and OCR review endpoints."""
from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    assert_same_college, get_current_user, get_request_context, require_teacher, scoped_query,
)
from app.core.config import get_settings
from app.core.errors import (
    AppError, NotFoundError, PermissionDeniedError, ValidationError,
    WorkflowStateError,
)
from app.core.logging import get_logger
from app.db.enums import JobType, SheetStatus
from app.db.models import (
    AIJob, AnswerEvidence, AnswerPage, AnswerSheet, Evaluation, Examination,
    MarkingRubric, Question, Student, StudentAnswer, User,
)
from app.db.session import get_db
from app.schemas.answer_sheet import (
    AnswerPageOut, AnswerSheetOut, BulkUploadOut, EvaluationOut, EvidenceOut,
    ReviewItemOut, SheetReviewOut, UploadResultItem,
)
from app.schemas.common import JobAccepted, OperationResult, Page
from app.schemas.ocr import OCRCorrectionIn, OCRResultOut
from app.services import audit
from app.services.exam.answer_sheet_service import create_answer_sheet
from app.services.exam.review_service import active_publication
from app.services.exam.scoring import compute_sheet_totals
from app.services.storage import get_storage
from app.workers.jobs import job_status_payload
from app.workers.tasks.pipeline import (
    process_answer_sheet_task, process_examination_batch_task,
)

logger = get_logger(__name__)
router = APIRouter(tags=["answer-sheets"])


def _load_sheet(db: Session, sheet_id: uuid.UUID, user: User) -> AnswerSheet:
    sheet = db.get(AnswerSheet, sheet_id)
    if sheet is None:
        raise NotFoundError("Answer sheet not found")
    assert_same_college(user, sheet.college_id)
    return sheet


def _sheet_out(db: Session, sheet: AnswerSheet) -> AnswerSheetOut:
    out = AnswerSheetOut.model_validate(sheet)
    student = db.get(Student, sheet.student_id)
    if student:
        out.student_roll_number = student.roll_number
        out.student_name = student.full_name_hindi or student.full_name
    return out


@router.post("/exams/{examination_id}/answer-sheets", response_model=BulkUploadOut, status_code=201)
async def upload_answer_sheets(
    examination_id: uuid.UUID,
    request: Request,
    files: List[UploadFile] = File(...),
    roll_numbers: List[str] = Form(...),
    start_processing: bool = Form(default=True),
    allow_resubmission: bool = Form(default=False),
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> BulkUploadOut:
    """Upload one or many answer sheets.

    ``roll_numbers[i]`` maps to ``files[i]``. Each file is handled
    independently: one rejected sheet in a batch of three hundred does not roll
    back the other two hundred and ninety-nine.
    """
    examination = db.get(Examination, examination_id)
    if examination is None:
        raise NotFoundError("Examination not found")
    assert_same_college(actor, examination.college_id)

    if len(files) != len(roll_numbers):
        raise ValidationError(
            f"{len(files)} file(s) supplied but {len(roll_numbers)} roll "
            f"number(s); they must correspond one to one",
            details={"files": len(files), "roll_numbers": len(roll_numbers)},
        )

    batch_id = uuid.uuid4() if len(files) > 1 else None
    items: List[UploadResultItem] = []
    created_ids: List[str] = []

    for upload, roll in zip(files, roll_numbers):
        filename = upload.filename or "upload"
        roll = (roll or "").strip()
        try:
            student = db.scalars(
                select(Student).where(
                    Student.college_id == examination.college_id,
                    Student.roll_number == roll,
                )
            ).first()
            if student is None:
                raise NotFoundError(
                    f"No student with roll number {roll!r} in this college"
                )
            data = await upload.read()
            sheet = create_answer_sheet(
                db,
                examination=examination,
                student=student,
                uploaded_by=actor,
                file_bytes=data,
                filename=filename,
                declared_content_type=upload.content_type or "application/octet-stream",
                batch_id=batch_id,
                allow_resubmission=allow_resubmission,
            )
            db.commit()
            created_ids.append(str(sheet.id))
            items.append(
                UploadResultItem(
                    filename=filename, status="uploaded",
                    answer_sheet_id=str(sheet.id), student_roll_number=roll,
                )
            )
        except AppError as exc:
            db.rollback()
            items.append(
                UploadResultItem(
                    filename=filename, status="rejected", student_roll_number=roll,
                    error_code=exc.code, message=exc.message,
                )
            )
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.exception("answer_sheet_upload_failed filename=%s", filename)
            items.append(
                UploadResultItem(
                    filename=filename, status="rejected", student_roll_number=roll,
                    error_code="UPLOAD_FAILED", message=type(exc).__name__,
                )
            )

    job_ids: List[str] = []
    if start_processing and created_ids:
        for sheet_id in created_ids:
            job_ids.append(
                process_answer_sheet_task.delay(sheet_id, requested_by=str(actor.id)).id
            )

    audit.record(
        db, action="answer_sheets.uploaded", entity_type="examination",
        entity_id=examination.id, actor=actor, college_id=examination.college_id,
        summary=(
            f"Uploaded {len(created_ids)} answer sheet(s), "
            f"{len(items) - len(created_ids)} rejected"
        ),
        request_context=get_request_context(request),
    )
    db.commit()

    return BulkUploadOut(
        uploaded=len(created_ids),
        rejected=len(items) - len(created_ids),
        items=items,
        job_ids=job_ids,
    )


@router.get("/exams/{examination_id}/answer-sheets", response_model=Page[AnswerSheetOut])
def list_answer_sheets(
    examination_id: uuid.UUID,
    status: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page:
    examination = db.get(Examination, examination_id)
    if examination is None:
        raise NotFoundError("Examination not found")
    assert_same_college(user, examination.college_id)

    stmt = select(AnswerSheet).where(AnswerSheet.examination_id == examination_id)
    if status:
        stmt = stmt.where(AnswerSheet.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(AnswerSheet.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return Page[AnswerSheetOut](
        items=[_sheet_out(db, r) for r in rows],
        total=total, page=page, page_size=page_size,
    )


@router.get("/answer-sheets/{sheet_id}", response_model=AnswerSheetOut)
def get_answer_sheet(
    sheet_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AnswerSheetOut:
    return _sheet_out(db, _load_sheet(db, sheet_id, user))


@router.get("/answer-sheets/{sheet_id}/status")
def answer_sheet_status(
    sheet_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """Processing status, for the progress screens. Cheap enough to poll."""
    sheet = _load_sheet(db, sheet_id, user)
    pages = db.scalars(
        select(AnswerPage)
        .where(AnswerPage.answer_sheet_id == sheet.id)
        .order_by(AnswerPage.page_number)
    ).all()
    jobs = db.scalars(
        select(AIJob)
        .where(AIJob.answer_sheet_id == sheet.id)
        .order_by(AIJob.created_at.desc())
        .limit(20)
    ).all()
    totals = compute_sheet_totals(db, sheet)
    return {
        "answer_sheet_id": str(sheet.id),
        "status": sheet.status,
        "progress": sheet.progress,
        "processing_error": sheet.processing_error,
        "page_count": sheet.page_count,
        "pages": [
            {
                "page_number": p.page_number,
                "ocr_status": p.ocr_status,
                "ocr_confidence": p.ocr_confidence,
                "ocr_provider": p.ocr_provider,
                "error": p.ocr_error,
            }
            for p in pages
        ],
        "jobs": [job_status_payload(j) for j in jobs],
        "totals": {
            "total_awarded": totals.total_awarded,
            "total_maximum": totals.total_maximum,
            "percentage": totals.percentage,
            "evaluated_questions": totals.evaluated_questions,
            "total_questions": totals.total_questions,
            "pending_questions": totals.pending_questions,
            "needs_review_questions": totals.needs_review_questions,
        },
    }


@router.post("/answer-sheets/{sheet_id}/process", response_model=JobAccepted, status_code=202)
def process_answer_sheet(
    sheet_id: uuid.UUID,
    evaluate: bool = Query(default=True),
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> JobAccepted:
    """Start (or restart) processing. Returns immediately with a job id."""
    sheet = _load_sheet(db, sheet_id, actor)
    if sheet.status in (SheetStatus.PUBLISHED.value,):
        raise WorkflowStateError(
            "This sheet's results are published; revoke the publication before "
            "reprocessing it"
        )
    task = process_answer_sheet_task.delay(
        str(sheet.id), requested_by=str(actor.id), evaluate=evaluate
    )
    db.commit()
    return JobAccepted(
        task_id=task.id,
        status="queued",
        message=(
            f"Processing started for {sheet.original_file_name}. "
            f"Poll the status endpoint for progress."
        ),
        status_url=f"/api/v1/answer-sheets/{sheet.id}/status",
    )


@router.post("/exams/{examination_id}/process", response_model=JobAccepted, status_code=202)
def process_examination(
    examination_id: uuid.UUID,
    evaluate: bool = Query(default=True),
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> JobAccepted:
    """Process every pending sheet in an examination (bulk)."""
    examination = db.get(Examination, examination_id)
    if examination is None:
        raise NotFoundError("Examination not found")
    assert_same_college(actor, examination.college_id)
    task = process_examination_batch_task.delay(
        str(examination.id), requested_by=str(actor.id), evaluate=evaluate
    )
    return JobAccepted(
        task_id=task.id,
        status="queued",
        message="Batch processing started for all pending answer sheets.",
        status_url=f"/api/v1/exams/{examination.id}/answer-sheets",
    )


# ----------------------------------------------------------------- OCR review

@router.get("/answers/{answer_id}/ocr-result", response_model=OCRResultOut)
def get_ocr_result(
    answer_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> OCRResultOut:
    answer = db.get(StudentAnswer, answer_id)
    if answer is None:
        raise NotFoundError("Answer not found")
    assert_same_college(user, answer.college_id)
    question = db.get(Question, answer.question_id)
    page = db.scalars(
        select(AnswerPage)
        .where(AnswerPage.answer_sheet_id == answer.answer_sheet_id)
        .order_by(AnswerPage.page_number)
    ).first()
    corrector = db.get(User, answer.corrected_by) if answer.corrected_by else None

    return OCRResultOut(
        student_answer_id=str(answer.id),
        question_id=str(answer.question_id),
        question_number=question.question_number if question else "",
        question_text=(question.question_text_hindi or question.question_text)
        if question else "",
        ocr_status=answer.ocr_status,
        ocr_text=answer.ocr_text,
        ocr_confidence=answer.ocr_confidence,
        corrected_text=answer.corrected_text,
        corrected_at=answer.corrected_at.isoformat() if answer.corrected_at else None,
        corrected_by_name=corrector.full_name if corrector else None,
        correction_note=answer.correction_note,
        is_illegible=answer.is_illegible,
        mapping_confirmed=answer.mapping_confirmed,
        mapping_confidence=answer.mapping_confidence,
        word_count=answer.word_count,
        effective_text=answer.effective_text,
        text_source="teacher_corrected" if (answer.corrected_text or "").strip() else "ocr",
        evidence=[
            EvidenceOut(
                answer_page_id=str(e.answer_page_id),
                page_number=e.sequence,
                region_id=e.region_id,
                text_snippet=e.text_snippet,
                bbox=(
                    {
                        "x": e.bbox_x, "y": e.bbox_y,
                        "width": e.bbox_width, "height": e.bbox_height,
                    }
                    if e.bbox_x is not None else None
                ),
                confidence=e.confidence,
            ).model_dump()
            for e in (answer.evidence or [])
        ],
        provider=page.ocr_provider if page else None,
        provider_model=page.ocr_model if page else None,
        error_message=page.ocr_error if page else None,
    )


@router.patch("/answers/{answer_id}/ocr-result", response_model=OCRResultOut)
def correct_ocr_result(
    answer_id: uuid.UUID,
    payload: OCRCorrectionIn,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> OCRResultOut:
    """Save a teacher's transcription.

    The raw OCR output in ``ocr_text`` is never touched: the correction is
    stored alongside it, so the original machine reading stays auditable and
    available for measuring recognition accuracy.
    """
    from datetime import datetime, timezone

    from app.db.enums import OCRStatus, ReviewActionType
    from app.db.models import ReviewAction

    answer = db.get(StudentAnswer, answer_id)
    if answer is None:
        raise NotFoundError("Answer not found")
    assert_same_college(actor, answer.college_id)
    sheet = db.get(AnswerSheet, answer.answer_sheet_id)
    if sheet and sheet.status == SheetStatus.PUBLISHED.value:
        raise WorkflowStateError(
            "Results for this sheet are published; revoke the publication "
            "before correcting the transcription"
        )

    before = {
        "corrected_text": answer.corrected_text,
        "is_illegible": answer.is_illegible,
        "mapping_confirmed": answer.mapping_confirmed,
        "question_id": str(answer.question_id),
    }

    if payload.reassign_to_question_id is not None:
        target = db.get(Question, uuid.UUID(payload.reassign_to_question_id))
        if target is None or target.examination_id != answer.examination_id:
            raise ValidationError(
                "The target question does not belong to this examination"
            )
        clash = db.scalars(
            select(StudentAnswer).where(
                StudentAnswer.answer_sheet_id == answer.answer_sheet_id,
                StudentAnswer.question_id == target.id,
                StudentAnswer.id != answer.id,
            )
        ).first()
        if clash is not None and (clash.effective_text or "").strip():
            raise ValidationError(
                f"Question {target.question_number} already has an answer on this "
                f"sheet. Clear it before reassigning."
            )
        if clash is not None:
            db.delete(clash)
            db.flush()
        answer.question_id = target.id
        answer.mapping_confirmed = True

    if payload.corrected_text is not None:
        answer.corrected_text = payload.corrected_text
        answer.corrected_by = actor.id
        answer.corrected_at = datetime.now(timezone.utc)
        answer.word_count = len(
            [w for w in (payload.corrected_text or "").split() if w.strip()]
        )
        answer.is_attempted = bool((payload.corrected_text or "").strip())
        answer.ocr_status = OCRStatus.MANUALLY_CORRECTED.value
    if payload.is_illegible is not None:
        answer.is_illegible = payload.is_illegible
        if payload.is_illegible:
            answer.ocr_status = OCRStatus.ILLEGIBLE.value
    if payload.mapping_confirmed is not None:
        answer.mapping_confirmed = payload.mapping_confirmed
    if payload.correction_note is not None:
        answer.correction_note = payload.correction_note

    db.add(
        ReviewAction(
            college_id=answer.college_id,
            actor_id=actor.id,
            action_type=ReviewActionType.OCR_CORRECTED.value,
            note=payload.correction_note,
            payload={
                "student_answer_id": str(answer.id),
                "reassigned": payload.reassign_to_question_id is not None,
            },
        )
    )
    audit.record(
        db, action="answer.ocr_corrected", entity_type="student_answer",
        entity_id=answer.id, actor=actor, college_id=answer.college_id,
        summary="Transcription corrected by teacher",
        before_state=before,
        after_state={
            "corrected_text_length": len(answer.corrected_text or ""),
            "is_illegible": answer.is_illegible,
            "mapping_confirmed": answer.mapping_confirmed,
            "question_id": str(answer.question_id),
        },
        request_context=get_request_context(request),
    )
    db.commit()
    return get_ocr_result(answer_id, db=db, user=actor)


@router.get("/answer-sheets/{sheet_id}/pages/{page_number}/image")
def get_page_image(
    sheet_id: uuid.UUID,
    page_number: int,
    original: bool = Query(default=True, description="Serve the untouched scan"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Stream a page image for the review UI.

    Defaults to the ORIGINAL scan. The preprocessed derivative is available
    behind ``original=false`` for debugging the pipeline, but a teacher reviews
    against what the student actually wrote.
    """
    from fastapi.responses import Response

    sheet = _load_sheet(db, sheet_id, user)
    page = db.scalars(
        select(AnswerPage).where(
            AnswerPage.answer_sheet_id == sheet.id,
            AnswerPage.page_number == page_number,
        )
    ).first()
    if page is None:
        raise NotFoundError(f"Page {page_number} not found on this answer sheet")

    key = page.storage_key if original else (
        page.preprocessed_storage_key or page.storage_key
    )
    data = get_storage().get(key)
    return Response(
        content=data,
        media_type="image/png",
        headers={
            "Cache-Control": "private, max-age=3600",
            "Content-Disposition": f'inline; filename="page-{page_number}.png"',
        },
    )


@router.get("/answer-sheets/{sheet_id}/original")
def get_original_upload(
    sheet_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Stream the uploaded file exactly as it was received.

    ``/pages/{n}/image`` serves a page *rendering* - a PDF has to be
    rasterised, and a single uploaded image is normalised to PNG so the review
    UI has one format to display. That rendering is a derivative. This endpoint
    serves the submitted bytes themselves, unaltered, so the original scanned
    document remains retrievable and its checksum verifiable for as long as the
    record exists.
    """
    from fastapi.responses import Response

    sheet = _load_sheet(db, sheet_id, user)
    data = get_storage().get(sheet.storage_key)
    return Response(
        content=data,
        media_type=sheet.content_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "Content-Disposition": (
                f'inline; filename="{sheet.original_file_name}"'
            ),
            # Lets a reviewer confirm the served bytes are the stored ones.
            "X-Content-SHA256": sheet.checksum_sha256 or "",
        },
    )
