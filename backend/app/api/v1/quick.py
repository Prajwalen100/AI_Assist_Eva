"""Simple mode endpoints.

Four routes, which is the whole product:

    POST /quick/evaluate          upload, mark, return the result
    GET  /quick/runs              what has been marked before
    GET  /quick/runs/{id}         one result again
    PATCH /quick/answers/{id}/mark  change one mark
    POST /quick/runs/{id}/approve   the teacher signs it off

Everything heavier - rubric authoring, batch intake, publication, cost
dashboards - still exists in the service layer and is still tested, but it
is not reachable from simple mode and has no UI.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    assert_same_college, get_request_context, require_teacher,
)
from app.core.errors import NotFoundError, ValidationError, WorkflowStateError
from app.db.enums import (
    EvaluationSource, EvaluationStatus, JobStatus, SheetStatus,
)
from app.db.models import (
    AIJob, AnswerSheet, Evaluation, Examination, Question, ScoreComponent,
    StudentAnswer, User,
)
from app.db.session import get_db
from app.services import audit
from app.services.quick.calibration import calibration_status
from app.services.quick.runner import UploadedDocument, start_run, step_run

router = APIRouter(tags=["quick"])


@router.post("/quick/start")
async def start(
    answer_sheet: UploadFile = File(..., description="The student's script"),
    question_paper: Optional[UploadFile] = File(
        default=None, description="Omit when combined=true"
    ),
    combined: bool = Form(
        default=False,
        description="The answer file also contains the questions",
    ),
    title: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    """Accept the upload and plan the work. Makes no model calls.

    Returns at once; the caller then drives /step and watches the progress.
    """
    answers = UploadedDocument(
        filename=answer_sheet.filename or "answers",
        content_type=answer_sheet.content_type or "application/octet-stream",
        data=await answer_sheet.read(),
    )
    questions = None
    if question_paper is not None and not combined:
        questions = UploadedDocument(
            filename=question_paper.filename or "questions",
            content_type=question_paper.content_type or "application/octet-stream",
            data=await question_paper.read(),
        )

    job = start_run(
        db, user=user, answers_document=answers,
        questions_document=questions, combined=combined, title=title,
    )
    db.commit()
    return {
        "run_id": str(job.id),
        "examination_id": str(job.examination_id),
        "phase": "extract",
        "completed": 0,
        "total": job.total_units or 0,
        "percent": 0,
        "done": False,
        "label": "Ready",
    }


@router.post("/quick/runs/{examination_id}/step")
def step(
    examination_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    """Advance the run by one unit: one page batch, or one question.

    Each call is seconds rather than minutes, which is what lets the UI show
    progress - and what stops a long booklet dying in a timeout with no
    record of how far it got.
    """
    examination = db.get(Examination, examination_id)
    if examination is None:
        raise NotFoundError("Not found")
    assert_same_college(user, examination.college_id)

    job = db.scalars(
        select(AIJob)
        .where(AIJob.examination_id == examination_id)
        .order_by(AIJob.created_at.desc())
    ).first()
    if job is None:
        raise NotFoundError("No run in progress for this evaluation")
    if job.status == JobStatus.SUCCEEDED.value:
        return {
            "phase": "done", "done": True, "percent": 100,
            "completed": job.completed_units, "total": job.total_units or 0,
            "label": "Finished", "warnings": (job.payload or {}).get("warnings", []),
        }

    try:
        progress = step_run(db, job)
    except ValidationError:
        # The run cannot continue - record that on the job so the next poll
        # does not loop forever, then let the error reach the caller.
        job.status = JobStatus.FAILED.value
        job.finished_at = datetime.now(timezone.utc)
        db.commit()
        raise

    db.commit()
    return progress


@router.get("/quick/calibration")
def calibration(
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    """What the system has learned from this teacher's corrections.

    Deliberately shows the measurement, not a claim. If agreement has not
    improved, this says so - a loop nobody can check is a loop that can
    quietly get worse.
    """
    return calibration_status(db, user.college_id)


@router.get("/quick/runs")
def list_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    """Everything this college has marked, newest first."""
    stmt = (
        select(Examination)
        .join(AnswerSheet, AnswerSheet.examination_id == Examination.id)
        .where(Examination.college_id == user.college_id)
        .order_by(Examination.created_at.desc())
    )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.offset((page - 1) * page_size).limit(page_size)
    ).unique().all()

    items = []
    for examination in rows:
        sheet = db.scalars(
            select(AnswerSheet).where(
                AnswerSheet.examination_id == examination.id
            )
        ).first()
        awarded, count, flagged = _totals(db, examination.id)
        items.append(
            {
                "examination_id": str(examination.id),
                "answer_sheet_id": str(sheet.id) if sheet else None,
                "title": examination.title,
                "created_at": examination.created_at.isoformat(),
                "question_count": count,
                "total_awarded": awarded,
                "total_maximum": examination.maximum_marks,
                "needs_review": flagged,
                "approved": sheet.status == SheetStatus.APPROVED.value
                if sheet else False,
            }
        )
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/quick/runs/{examination_id}")
def get_run(
    examination_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    examination = db.get(Examination, examination_id)
    if examination is None:
        raise NotFoundError("Not found")
    assert_same_college(user, examination.college_id)
    return _result_payload(db, examination_id)


@router.patch("/quick/answers/{answer_id}/mark")
def amend_mark(
    answer_id: uuid.UUID,
    payload: Dict[str, Any],
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    """Change one mark.

    This writes a NEW evaluation row and supersedes the old one, exactly as
    the full workflow does. The model's original proposal stays on record,
    so "what did the AI say before the teacher changed it?" is always
    answerable.
    """
    answer = db.get(StudentAnswer, answer_id)
    if answer is None:
        raise NotFoundError("Answer not found")
    assert_same_college(user, answer.college_id)

    question = db.get(Question, answer.question_id)
    try:
        awarded = float(payload.get("awarded_marks"))
    except (TypeError, ValueError):
        raise ValidationError("awarded_marks must be a number")
    if awarded < 0 or awarded > question.maximum_marks:
        raise ValidationError(
            f"Marks must be between 0 and {question.maximum_marks}.",
            details={"maximum_marks": question.maximum_marks},
        )

    sheet = db.get(AnswerSheet, answer.answer_sheet_id)
    if sheet is not None and sheet.status == SheetStatus.APPROVED.value:
        raise WorkflowStateError(
            "This result has been approved. Marks can no longer be changed."
        )

    previous = db.scalars(
        select(Evaluation).where(
            Evaluation.student_answer_id == answer.id,
            Evaluation.is_current.is_(True),
        )
    ).first()
    attempt = (previous.attempt + 1) if previous else 1
    if previous is not None:
        previous.is_current = False
        if previous.status == EvaluationStatus.COMPLETED.value:
            previous.status = EvaluationStatus.SUPERSEDED.value
        db.flush()

    evaluation = Evaluation(
        college_id=answer.college_id,
        examination_id=answer.examination_id,
        student_answer_id=answer.id,
        question_id=answer.question_id,
        created_by=user.id,
        attempt=attempt,
        source=EvaluationSource.TEACHER_OVERRIDE.value,
        status=EvaluationStatus.COMPLETED.value,
        is_current=True,
        maximum_marks=question.maximum_marks,
        awarded_marks=round(awarded, 2),
        feedback_hindi=str(payload.get("feedback") or "")[:4000],
        manual_review_required=False,
        model_id=previous.model_id if previous else None,
        supersedes_id=previous.id if previous else None,
    )
    db.add(evaluation)
    audit.record(
        db, action="quick.mark_amended", entity_type="evaluation",
        entity_id=evaluation.id, actor=user,
        summary=(
            f"Q{question.question_number}: "
            f"{previous.awarded_marks if previous else '-'} → {awarded}"
        ),
        before_state={"awarded_marks": previous.awarded_marks} if previous else {},
        after_state={"awarded_marks": awarded},
    )
    db.commit()
    return _result_payload(db, answer.examination_id)


@router.post("/quick/runs/{examination_id}/approve")
def approve_run(
    examination_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Dict[str, Any]:
    """The teacher signs the marks off. This is the gate.

    Nothing about the result is final until a human presses this.
    """
    examination = db.get(Examination, examination_id)
    if examination is None:
        raise NotFoundError("Not found")
    assert_same_college(user, examination.college_id)

    sheet = db.scalars(
        select(AnswerSheet).where(AnswerSheet.examination_id == examination_id)
    ).first()
    if sheet is None:
        raise NotFoundError("Nothing to approve")
    if sheet.status == SheetStatus.APPROVED.value:
        return _result_payload(db, examination_id)

    sheet.status = SheetStatus.APPROVED.value
    sheet.approved_by = user.id
    from datetime import datetime, timezone

    sheet.approved_at = datetime.now(timezone.utc)
    audit.record(
        db, action="quick.approved", entity_type="answer_sheet",
        entity_id=sheet.id, actor=user,
        summary=f"Approved marks for {examination.title}",
    )
    db.commit()
    return _result_payload(db, examination_id)


# ------------------------------------------------------------------ payloads

def _totals(db: Session, examination_id: uuid.UUID):
    rows = db.scalars(
        select(Evaluation).where(
            Evaluation.examination_id == examination_id,
            Evaluation.is_current.is_(True),
        )
    ).all()
    awarded = round(sum(r.awarded_marks or 0 for r in rows), 2)
    flagged = sum(1 for r in rows if r.manual_review_required)
    return awarded, len(rows), flagged


def _result_payload(
    db: Session,
    examination_id: uuid.UUID,
    extra_warnings: Optional[List[str]] = None,
) -> Dict[str, Any]:
    examination = db.get(Examination, examination_id)
    sheet = db.scalars(
        select(AnswerSheet).where(AnswerSheet.examination_id == examination_id)
    ).first()
    questions = db.scalars(
        select(Question)
        .where(Question.examination_id == examination_id)
        .order_by(Question.display_order)
    ).all()

    items: List[Dict[str, Any]] = []
    awarded_total = 0.0
    flagged = 0
    for question in questions:
        answer = db.scalars(
            select(StudentAnswer).where(
                StudentAnswer.question_id == question.id
            )
        ).first()
        evaluation = None
        if answer is not None:
            evaluation = db.scalars(
                select(Evaluation).where(
                    Evaluation.student_answer_id == answer.id,
                    Evaluation.is_current.is_(True),
                )
            ).first()
        points = []
        if evaluation is not None:
            points = [
                {
                    "point": c.criterion,
                    "credited": c.feedback == "credited",
                    "evidence": c.evidence,
                }
                for c in db.scalars(
                    select(ScoreComponent)
                    .where(ScoreComponent.evaluation_id == evaluation.id)
                    .order_by(ScoreComponent.sequence)
                ).all()
            ]
        if evaluation is not None:
            awarded_total += evaluation.awarded_marks or 0
            if evaluation.manual_review_required:
                flagged += 1
        items.append(
            {
                "question_id": str(question.id),
                "question_number": question.question_number,
                "question_text": question.question_text,
                "maximum_marks": question.maximum_marks,
                "answer_id": str(answer.id) if answer else None,
                "answer_text": (answer.corrected_text or answer.ocr_text or "")
                if answer else "",
                "awarded_marks": evaluation.awarded_marks if evaluation else None,
                "verdict": _verdict(evaluation, question, answer),
                "feedback": _feedback_for(
                    evaluation,
                    (answer.corrected_text or answer.ocr_text or "")
                    if answer else "",
                ),
                "feedback_hindi": evaluation.feedback_hindi if evaluation else "",
                "feedback_english": (
                    evaluation.feedback_english if evaluation else ""
                ),
                "confidence": evaluation.evaluation_confidence
                if evaluation else None,
                "needs_teacher_review": bool(
                    evaluation and evaluation.manual_review_required
                ),
                "review_reason": "; ".join(evaluation.review_reasons or [])
                if evaluation else "",
                "amended_by_teacher": bool(
                    evaluation
                    and evaluation.source == EvaluationSource.TEACHER_OVERRIDE.value
                ),
                "points": points,
            }
        )

    # Warnings are accumulated on the run's job (capped marks, unpaired
    # answers, assumed allocations). They belong with the result, not only
    # in the step response the UI may have already scrolled past.
    job = db.scalars(
        select(AIJob)
        .where(AIJob.examination_id == examination_id)
        .order_by(AIJob.created_at.desc())
    ).first()
    warnings = list(extra_warnings or [])
    for warning in (job.payload or {}).get("warnings", []) if job else []:
        if warning not in warnings:
            warnings.append(warning)

    return {
        "examination_id": str(examination_id),
        "answer_sheet_id": str(sheet.id) if sheet else None,
        "title": examination.title if examination else "",
        "created_at": examination.created_at.isoformat() if examination else None,
        "total_awarded": round(awarded_total, 2),
        "total_maximum": examination.maximum_marks if examination else 0,
        "percentage": round(
            awarded_total / examination.maximum_marks * 100, 1
        ) if examination and examination.maximum_marks else 0.0,
        "needs_review": flagged,
        "approved": sheet.status == SheetStatus.APPROVED.value if sheet else False,
        "warnings": warnings,
        "questions": items,
    }


#: Devanagari. Used to decide which feedback to show, derived from the
#: student's own words rather than from a stored flag that could drift.
_DEVANAGARI = range(0x0900, 0x0980)


def _wrote_in_hindi(text: str) -> bool:
    """Whether this answer is mostly Devanagari.

    "Mostly", not "contains any": an English answer citing one Hindi term is
    an English answer, and its author wants English feedback.
    """
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return True            # nothing to go on; Hindi is the house default
    devanagari = sum(1 for c in letters if ord(c) in _DEVANAGARI)
    return devanagari * 2 >= len(letters)


def _feedback_for(evaluation: Optional[Evaluation], answer_text: str) -> str:
    """The feedback in the language the student actually wrote in."""
    if evaluation is None:
        return ""
    hindi = (evaluation.feedback_hindi or "").strip()
    english = (evaluation.feedback_english or "").strip()
    if _wrote_in_hindi(answer_text):
        return hindi or english
    return english or hindi


def _verdict(
    evaluation: Optional[Evaluation],
    question: Question,
    answer: Optional[StudentAnswer] = None,
) -> str:
    """Correct / partial / incorrect, derived from the mark.

    Derived rather than stored so a teacher's amendment moves the tick or
    cross with it - a mark changed to full that still showed a cross would
    be worse than showing nothing.

    "Unanswered" is checked BEFORE the mark, because both score zero and they
    are not the same thing. Showing a cross against a question the student
    never reached says they got it wrong, which is a different and unfair
    claim - and it is precisely the conflation this platform exists to avoid.
    """
    if evaluation is None:
        return "pending"
    if evaluation.status == EvaluationStatus.FAILED.value:
        return "error"
    if answer is not None and not answer.is_attempted:
        return "unanswered"
    awarded = evaluation.awarded_marks or 0
    maximum = question.maximum_marks or 0
    if maximum <= 0:
        return "pending"
    ratio = awarded / maximum
    if awarded <= 0:
        return "incorrect"
    if ratio >= 0.9:
        return "correct"
    if ratio >= 0.35:
        return "partial"
    return "incorrect"
