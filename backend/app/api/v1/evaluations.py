"""Evaluation, teacher review and publication endpoints."""
from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    assert_same_college, get_current_user, get_request_context, require_teacher,
)
from app.core.errors import (
    AINotConfiguredError, NotFoundError, ValidationError, WorkflowStateError,
)
from app.db.enums import JobType, SheetStatus
from app.db.models import (
    AnswerPage, AnswerSheet, Evaluation, EvaluationReview, Examination,
    MarkingRubric, Question, Student, StudentAnswer, Subject, User,
)
from app.db.session import get_db
from app.schemas.answer_sheet import (
    AnswerPageOut, EvaluationOut, EvidenceOut, MarksUpdateIn, PublishIn,
    ReviewItemOut, SheetApprovalIn, SheetReviewOut,
)
from app.schemas.common import JobAccepted, OperationResult
from app.services.ai.provider import get_ai_client
from app.services.exam import review_service
from app.services.exam.scoring import compute_sheet_totals
from app.workers.tasks.pipeline import evaluate_answer_task

router = APIRouter(tags=["evaluations"])


def _load_evaluation(db: Session, evaluation_id: uuid.UUID, user: User) -> Evaluation:
    evaluation = db.get(Evaluation, evaluation_id)
    if evaluation is None:
        raise NotFoundError("Evaluation not found")
    assert_same_college(user, evaluation.college_id)
    return evaluation


@router.post("/answers/{answer_id}/evaluate", response_model=JobAccepted, status_code=202)
def evaluate_answer_endpoint(
    answer_id: uuid.UUID,
    force: bool = Query(default=False, description="Re-evaluate even if a mark exists"),
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> JobAccepted:
    answer = db.get(StudentAnswer, answer_id)
    if answer is None:
        raise NotFoundError("Answer not found")
    assert_same_college(actor, answer.college_id)

    # Pre-flight, before anything is queued. Returning 202 "queued" for a job
    # that cannot possibly run is a fake success response (Phase 17): the UI
    # would show a spinner, the task would fail out of band, and the teacher
    # would have no idea why no mark appeared. Say so now instead, and point
    # at the manual-marks endpoint that still works.
    client = get_ai_client()
    if not client.is_configured:
        raise AINotConfiguredError(
            "AI evaluation is not configured on this deployment, so this "
            "answer cannot be graded automatically. Enter marks manually "
            "instead.",
            details={
                "provider": client.name,
                "required_env": client.required_env,
                "manual_marking_endpoint": (
                    f"/api/v1/answers/{answer.id}/marks"
                ),
            },
        )

    task = evaluate_answer_task.delay(
        str(answer.id), requested_by=str(actor.id), force=force
    )
    return JobAccepted(
        task_id=task.id,
        message="Evaluation queued for this answer.",
        status_url=f"/api/v1/answers/{answer.id}/evaluation",
    )


@router.post("/answers/{answer_id}/marks", response_model=EvaluationOut,
             status_code=201)
def record_manual_marks_endpoint(
    answer_id: uuid.UUID,
    payload: MarksUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> Evaluation:
    """Enter marks for an answer that has no AI evaluation.

    The teacher is the final authority on every mark, and that has to hold
    when the AI never ran - because no key is configured, because OCR could
    not read the page, or because evaluation failed. Without this a correctly
    reported NOT_CONFIGURED state would stop the workflow dead.
    """
    answer = db.get(StudentAnswer, answer_id)
    if answer is None:
        raise NotFoundError("Answer not found")
    assert_same_college(actor, answer.college_id)

    evaluation = review_service.record_manual_marks(
        db,
        student_answer=answer,
        reviewer=actor,
        criterion_marks=payload.criterion_marks,
        awarded_marks=payload.awarded_marks,
        feedback_hindi=payload.feedback_hindi,
        comment=payload.comment,
        request_context=get_request_context(request),
    )
    db.commit()
    db.refresh(evaluation)
    return evaluation


@router.get("/answers/{answer_id}/evaluation", response_model=Optional[EvaluationOut])
def get_answer_evaluation(
    answer_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Optional[Evaluation]:
    answer = db.get(StudentAnswer, answer_id)
    if answer is None:
        raise NotFoundError("Answer not found")
    assert_same_college(user, answer.college_id)
    return db.scalars(
        select(Evaluation).where(
            Evaluation.student_answer_id == answer.id,
            Evaluation.is_current.is_(True),
        )
    ).first()


@router.get("/evaluations/{evaluation_id}", response_model=EvaluationOut)
def get_evaluation(
    evaluation_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Evaluation:
    return _load_evaluation(db, evaluation_id, user)


@router.get("/evaluations/{evaluation_id}/history", response_model=List[EvaluationOut])
def evaluation_history(
    evaluation_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> List[Evaluation]:
    """The complete mark history for an answer (Phase 8).

    Every AI pass and every teacher override, oldest first, so a disputed mark
    can be traced end to end.
    """
    evaluation = _load_evaluation(db, evaluation_id, user)
    return list(
        db.scalars(
            select(Evaluation)
            .where(Evaluation.student_answer_id == evaluation.student_answer_id)
            .order_by(Evaluation.created_at)
        ).all()
    )


@router.post("/evaluations/{evaluation_id}/reevaluate", response_model=JobAccepted, status_code=202)
def reevaluate(
    evaluation_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> JobAccepted:
    evaluation = _load_evaluation(db, evaluation_id, actor)
    answer = db.get(StudentAnswer, evaluation.student_answer_id)
    sheet = db.get(AnswerSheet, answer.answer_sheet_id) if answer else None
    if sheet and sheet.status == SheetStatus.PUBLISHED.value:
        raise WorkflowStateError(
            "Results are published; revoke the publication before re-evaluating"
        )
    task = evaluate_answer_task.delay(
        str(evaluation.student_answer_id), requested_by=str(actor.id), force=True
    )
    return JobAccepted(
        task_id=task.id,
        message="Re-evaluation queued. The current mark stays in place until it completes.",
    )


@router.patch("/evaluations/{evaluation_id}/marks", response_model=EvaluationOut)
def update_marks(
    evaluation_id: uuid.UUID,
    payload: MarksUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> Evaluation:
    """Teacher mark override. Creates a new authoritative evaluation row."""
    evaluation = _load_evaluation(db, evaluation_id, actor)
    if not evaluation.is_current:
        raise ValidationError(
            "This evaluation has been superseded; override the current one instead"
        )
    override = review_service.override_marks(
        db,
        evaluation=evaluation,
        reviewer=actor,
        awarded_marks=payload.awarded_marks,
        criterion_marks=payload.criterion_marks,
        comment=payload.comment,
        request_context=get_request_context(request),
    )
    db.commit()
    return override


@router.post("/evaluations/{evaluation_id}/comment", response_model=OperationResult)
def add_comment(
    evaluation_id: uuid.UUID,
    payload: MarksUpdateIn,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> OperationResult:
    evaluation = _load_evaluation(db, evaluation_id, actor)
    if not payload.comment:
        raise ValidationError("A comment is required")
    review = review_service.add_review_comment(
        db, evaluation=evaluation, reviewer=actor, comment=payload.comment
    )
    db.commit()
    return OperationResult(
        message="Comment recorded", data={"review_id": str(review.id)}
    )


# ------------------------------------------------------------ review screen

@router.get("/answer-sheets/{sheet_id}/review", response_model=SheetReviewOut)
def sheet_review(
    sheet_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> SheetReviewOut:
    """Everything the side-by-side review screen needs, in one request.

    Deliberately one call rather than N+1: the review UI shows the scan beside
    the transcription, the AI feedback, the criterion marks and the evidence
    links, and a teacher moving between answers should not wait on a request
    per panel.
    """
    sheet = db.get(AnswerSheet, sheet_id)
    if sheet is None:
        raise NotFoundError("Answer sheet not found")
    assert_same_college(user, sheet.college_id)

    examination = db.get(Examination, sheet.examination_id)
    subject = db.get(Subject, examination.subject_id) if examination else None
    student = db.get(Student, sheet.student_id)

    pages = db.scalars(
        select(AnswerPage)
        .where(AnswerPage.answer_sheet_id == sheet.id)
        .order_by(AnswerPage.page_number)
    ).all()

    questions = {
        q.id: q
        for q in db.scalars(
            select(Question).where(Question.examination_id == sheet.examination_id)
        ).all()
    }
    rubrics = {
        r.question_id: r
        for r in db.scalars(
            select(MarkingRubric).where(
                MarkingRubric.examination_id == sheet.examination_id,
                MarkingRubric.is_current.is_(True),
            )
        ).all()
    }
    answers = db.scalars(
        select(StudentAnswer).where(StudentAnswer.answer_sheet_id == sheet.id)
    ).all()
    evaluations = {
        e.student_answer_id: e
        for e in db.scalars(
            select(Evaluation)
            .join(StudentAnswer, Evaluation.student_answer_id == StudentAnswer.id)
            .where(
                StudentAnswer.answer_sheet_id == sheet.id,
                Evaluation.is_current.is_(True),
            )
        ).all()
    }
    page_numbers = {p.id: p.page_number for p in pages}

    items: List[ReviewItemOut] = []
    for answer in sorted(
        answers,
        key=lambda a: questions[a.question_id].display_order
        if a.question_id in questions else 0,
    ):
        question = questions.get(answer.question_id)
        if question is None:
            continue
        rubric = rubrics.get(question.id)
        evaluation = evaluations.get(answer.id)
        corrected = (answer.corrected_text or "").strip()
        items.append(
            ReviewItemOut(
                student_answer_id=str(answer.id),
                question_id=str(question.id),
                question_number=question.question_number,
                question_text=question.question_text,
                question_text_hindi=question.question_text_hindi,
                maximum_marks=question.maximum_marks,
                question_type=question.question_type,
                is_optional=question.is_optional,
                ocr_status=answer.ocr_status,
                ocr_text=answer.ocr_text,
                ocr_confidence=answer.ocr_confidence,
                corrected_text=answer.corrected_text,
                effective_text=answer.effective_text,
                text_source="teacher_corrected" if corrected else "ocr",
                is_illegible=answer.is_illegible,
                mapping_confirmed=answer.mapping_confirmed,
                word_count=answer.word_count,
                correction_note=answer.correction_note,
                evaluation=(
                    EvaluationOut.model_validate(evaluation) if evaluation else None
                ),
                rubric_criteria=list(rubric.criteria) if rubric else [],
                evidence=[
                    EvidenceOut(
                        answer_page_id=str(e.answer_page_id),
                        page_number=page_numbers.get(e.answer_page_id),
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
                    )
                    for e in (answer.evidence or [])
                ],
            )
        )

    totals = compute_sheet_totals(db, sheet)
    from app.schemas.answer_sheet import AnswerSheetOut

    sheet_out = AnswerSheetOut.model_validate(sheet)
    if student:
        sheet_out.student_roll_number = student.roll_number
        sheet_out.student_name = student.full_name_hindi or student.full_name

    return SheetReviewOut(
        answer_sheet=sheet_out,
        examination_title=examination.title if examination else "",
        subject_name=subject.name if subject else "",
        maximum_marks=examination.maximum_marks if examination else 0.0,
        pages=[
            AnswerPageOut(
                **AnswerPageOut.model_validate(p).model_dump(
                    exclude={"image_url", "region_count"}
                ),
                image_url=f"/api/v1/answer-sheets/{sheet.id}/pages/{p.page_number}/image",
                region_count=len(p.ocr_regions or []),
            )
            for p in pages
        ],
        items=items,
        totals={
            "total_awarded": totals.total_awarded,
            "total_maximum": totals.total_maximum,
            "percentage": totals.percentage,
            "evaluated_questions": totals.evaluated_questions,
            "total_questions": totals.total_questions,
            "pending_questions": totals.pending_questions,
            "needs_review_questions": totals.needs_review_questions,
            "warnings": totals.warnings,
            "question_scores": [
                {
                    "question_id": str(s.question_id),
                    "question_number": s.question_number,
                    "maximum_marks": s.maximum_marks,
                    "awarded_marks": s.awarded_marks,
                    "counts_toward_total": s.counts_toward_total,
                    "excluded_reason": s.excluded_reason,
                    "needs_review": s.needs_review,
                }
                for s in totals.question_scores
            ],
        },
        results_published=review_service.active_publication(db, sheet.examination_id)
        is not None,
    )


@router.post("/answer-sheets/{sheet_id}/approve", response_model=OperationResult)
def approve_sheet(
    sheet_id: uuid.UUID,
    payload: SheetApprovalIn,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> OperationResult:
    sheet = db.get(AnswerSheet, sheet_id)
    if sheet is None:
        raise NotFoundError("Answer sheet not found")
    assert_same_college(actor, sheet.college_id)
    review_service.approve_answer_sheet(
        db, answer_sheet=sheet, reviewer=actor, remarks=payload.remarks,
        request_context=get_request_context(request),
    )
    db.commit()
    return OperationResult(
        message=f"Answer sheet approved with {sheet.total_awarded_marks} marks",
        data={
            "answer_sheet_id": str(sheet.id),
            "status": sheet.status,
            "total_awarded_marks": sheet.total_awarded_marks,
        },
    )


@router.post("/exams/{examination_id}/publish", response_model=OperationResult)
def publish(
    examination_id: uuid.UUID,
    payload: PublishIn,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> OperationResult:
    """Publish results. Requires an authorised human; the model cannot do this."""
    examination = db.get(Examination, examination_id)
    if examination is None:
        raise NotFoundError("Examination not found")
    assert_same_college(actor, examination.college_id)
    publication = review_service.publish_results(
        db,
        examination=examination,
        publisher=actor,
        notes=payload.notes,
        require_all_approved=payload.confirm_all_approved,
        request_context=get_request_context(request),
    )
    db.commit()
    return OperationResult(
        message=f"Published {publication.sheets_published} result(s)",
        data={
            "publication_id": str(publication.id),
            "version": publication.version,
            "sheets_published": publication.sheets_published,
            "published_at": publication.published_at.isoformat(),
        },
    )


@router.post("/exams/{examination_id}/unpublish", response_model=OperationResult)
def unpublish(
    examination_id: uuid.UUID,
    payload: PublishIn,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> OperationResult:
    examination = db.get(Examination, examination_id)
    if examination is None:
        raise NotFoundError("Examination not found")
    assert_same_college(actor, examination.college_id)
    publication = review_service.active_publication(db, examination.id)
    if publication is None:
        raise WorkflowStateError("No active publication to revoke")
    review_service.revoke_publication(
        db, publication=publication, actor=actor,
        reason=payload.notes or "No reason supplied",
        request_context=get_request_context(request),
    )
    db.commit()
    return OperationResult(message="Publication revoked; results are hidden again")


@router.get("/exams/{examination_id}/review-queue")
def review_queue(
    examination_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> dict:
    """Sheets awaiting a teacher, most-urgent first."""
    examination = db.get(Examination, examination_id)
    if examination is None:
        raise NotFoundError("Examination not found")
    assert_same_college(user, examination.college_id)

    sheets = db.scalars(
        select(AnswerSheet).where(AnswerSheet.examination_id == examination.id)
    ).all()
    rows = []
    for sheet in sheets:
        flagged = db.scalar(
            select(func.count(Evaluation.id))
            .join(StudentAnswer, Evaluation.student_answer_id == StudentAnswer.id)
            .where(
                StudentAnswer.answer_sheet_id == sheet.id,
                Evaluation.is_current.is_(True),
                Evaluation.manual_review_required.is_(True),
            )
        ) or 0
        student = db.get(Student, sheet.student_id)
        rows.append(
            {
                "answer_sheet_id": str(sheet.id),
                "roll_number": student.roll_number if student else None,
                "student_name": (student.full_name_hindi or student.full_name)
                if student else None,
                "status": sheet.status,
                "total_awarded_marks": sheet.total_awarded_marks,
                "flagged_answers": flagged,
                "progress": sheet.progress,
                "approved_at": sheet.approved_at.isoformat() if sheet.approved_at else None,
            }
        )
    rows.sort(key=lambda r: (-r["flagged_answers"], r["roll_number"] or ""))
    return {
        "examination_id": str(examination.id),
        "examination_title": examination.title,
        "maximum_marks": examination.maximum_marks,
        "total_sheets": len(rows),
        "awaiting_review": sum(
            1 for r in rows if r["status"] in ("evaluated", "under_review", "ocr_review")
        ),
        "approved": sum(1 for r in rows if r["status"] in ("approved", "published")),
        "items": rows,
    }
