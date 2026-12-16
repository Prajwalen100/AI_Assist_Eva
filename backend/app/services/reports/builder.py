"""Report data assembly (Phase 13).

Reports read stored marks. They never trigger an evaluation: Phase 14 is
explicit that regenerating a report must not re-evaluate answers, so every
function here is a pure read over ``evaluations`` and ``result_publications``.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.db.enums import EvaluationSource, SheetStatus
from app.db.models import (
    AnswerSheet, College, Evaluation, Examination, Question, Student,
    StudentAnswer, Subject, User,
)
from app.services.exam.review_service import active_publication
from app.services.exam.scoring import compute_sheet_totals


@dataclass
class StudentReport:
    college_name: str
    college_code: str
    student_name: str
    student_name_hindi: Optional[str]
    roll_number: str
    enrollment_number: Optional[str]
    examination_title: str
    subject_name: str
    semester: int
    academic_year: Optional[str]
    maximum_marks: float
    total_awarded: float
    percentage: float
    passing_marks: Optional[float]
    result_status: str
    teacher_remarks: Optional[str]
    published_at: Optional[datetime]
    approved_by_name: Optional[str]
    questions: List[Dict[str, Any]] = field(default_factory=list)
    is_provisional: bool = False


def build_student_report(db: Session, answer_sheet: AnswerSheet) -> StudentReport:
    examination = db.get(Examination, answer_sheet.examination_id)
    subject = db.get(Subject, examination.subject_id) if examination else None
    college = db.get(College, answer_sheet.college_id)
    student = db.get(Student, answer_sheet.student_id)
    approver = db.get(User, answer_sheet.approved_by) if answer_sheet.approved_by else None
    publication = active_publication(db, answer_sheet.examination_id) if examination else None

    totals = compute_sheet_totals(db, answer_sheet)
    questions = {
        q.id: q
        for q in db.scalars(
            select(Question).where(Question.examination_id == answer_sheet.examination_id)
        ).all()
    }
    evaluations = {
        e.question_id: e
        for e in db.scalars(
            select(Evaluation)
            .join(StudentAnswer, Evaluation.student_answer_id == StudentAnswer.id)
            .where(
                StudentAnswer.answer_sheet_id == answer_sheet.id,
                Evaluation.is_current.is_(True),
            )
        ).all()
    }

    rows: List[Dict[str, Any]] = []
    for score in totals.question_scores:
        question = questions.get(score.question_id)
        evaluation = evaluations.get(score.question_id)
        rows.append(
            {
                "question_number": score.question_number,
                "question_text": (
                    question.question_text_hindi or question.question_text
                ) if question else "",
                "maximum_marks": score.maximum_marks,
                "awarded_marks": score.awarded_marks,
                "counts_toward_total": score.counts_toward_total,
                "excluded_reason": score.excluded_reason,
                "feedback_hindi": evaluation.feedback_hindi if evaluation else None,
                "was_teacher_adjusted": bool(
                    evaluation and evaluation.source == EvaluationSource.TEACHER_OVERRIDE.value
                ),
            }
        )

    passing = examination.passing_marks if examination else None
    if passing is None:
        result_status = "Declared"
    else:
        result_status = "Pass" if totals.total_awarded >= passing else "Fail"

    return StudentReport(
        college_name=college.name if college else "",
        college_code=college.code if college else "",
        student_name=student.full_name if student else "",
        student_name_hindi=student.full_name_hindi if student else None,
        roll_number=student.roll_number if student else "",
        enrollment_number=student.enrollment_number if student else None,
        examination_title=examination.title if examination else "",
        subject_name=subject.name if subject else "",
        semester=examination.semester if examination else 0,
        academic_year=examination.academic_year if examination else None,
        maximum_marks=examination.maximum_marks if examination else totals.total_maximum,
        total_awarded=totals.total_awarded,
        percentage=totals.percentage,
        passing_marks=passing,
        result_status=result_status,
        teacher_remarks=answer_sheet.teacher_remarks,
        published_at=publication.published_at if publication else None,
        approved_by_name=approver.full_name if approver else None,
        questions=rows,
        # A marksheet printed before publication is watermarked provisional, so
        # an internal working copy cannot be mistaken for a declared result.
        is_provisional=publication is None,
    )


def build_examination_report(db: Session, examination: Examination) -> Dict[str, Any]:
    """Teacher-facing examination summary (Phase 13)."""
    sheets = db.scalars(
        select(AnswerSheet).where(AnswerSheet.examination_id == examination.id)
    ).all()
    subject = db.get(Subject, examination.subject_id)
    college = db.get(College, examination.college_id)
    questions = db.scalars(
        select(Question)
        .where(
            Question.examination_id == examination.id,
            Question.parent_question_id.is_(None),
        )
        .order_by(Question.display_order)
    ).all()

    per_student: List[Dict[str, Any]] = []
    question_totals: Dict[uuid.UUID, List[float]] = {q.id: [] for q in questions}
    completed = pending = manual_reviews = ai_overrides = 0
    manual_mark_entries = 0

    for sheet in sheets:
        totals = compute_sheet_totals(db, sheet)
        student = db.get(Student, sheet.student_id)
        if totals.pending_questions == 0:
            completed += 1
        else:
            pending += 1
        manual_reviews += totals.needs_review_questions

        for score in totals.question_scores:
            if score.awarded_marks is not None and score.question_id in question_totals:
                question_totals[score.question_id].append(score.awarded_marks)

        # An AI override means a teacher CHANGED a mark the model produced -
        # a disagreement rate worth reading. Counting every teacher_override
        # row conflated that with marks the teacher entered where the model
        # never ran (no API key, unreadable page, failed evaluation), which
        # made the figure read as model inaccuracy when it measured nothing
        # of the kind. Only rows that supersede an AI evaluation count.
        superseded = aliased(Evaluation)
        overrides = db.scalar(
            select(func.count(Evaluation.id))
            .join(StudentAnswer, Evaluation.student_answer_id == StudentAnswer.id)
            .join(superseded, Evaluation.supersedes_id == superseded.id)
            .where(
                StudentAnswer.answer_sheet_id == sheet.id,
                Evaluation.source == EvaluationSource.TEACHER_OVERRIDE.value,
                superseded.source.in_(
                    (
                        EvaluationSource.AI_PRIMARY.value,
                        EvaluationSource.AI_QUALITY_CHECK.value,
                    )
                ),
            )
        ) or 0
        ai_overrides += overrides

        # Marks a teacher entered with no model evaluation behind them. Kept
        # separate so the two are never read as the same thing.
        manual_entries = db.scalar(
            select(func.count(Evaluation.id))
            .join(StudentAnswer, Evaluation.student_answer_id == StudentAnswer.id)
            .where(
                StudentAnswer.answer_sheet_id == sheet.id,
                Evaluation.is_current.is_(True),
                Evaluation.source == EvaluationSource.TEACHER_OVERRIDE.value,
                Evaluation.supersedes_id.is_(None),
            )
        ) or 0
        manual_mark_entries += manual_entries

        per_student.append(
            {
                "answer_sheet_id": str(sheet.id),
                "roll_number": student.roll_number if student else "",
                "student_name": student.full_name if student else "",
                "student_name_hindi": student.full_name_hindi if student else None,
                "status": sheet.status,
                "total_awarded": totals.total_awarded,
                "total_maximum": totals.total_maximum,
                "percentage": totals.percentage,
                "pending_questions": totals.pending_questions,
                "flagged_questions": totals.needs_review_questions,
                "teacher_overrides": overrides,
                "approved": sheet.status in (
                    SheetStatus.APPROVED.value, SheetStatus.PUBLISHED.value
                ),
            }
        )

    per_student.sort(key=lambda r: r["roll_number"])
    scored = [r["total_awarded"] for r in per_student if r["pending_questions"] == 0]
    average = round(sum(scored) / len(scored), 2) if scored else 0.0

    question_performance = []
    for question in questions:
        marks = question_totals.get(question.id) or []
        question_performance.append(
            {
                "question_number": question.question_number,
                "question_text": question.question_text,
                "maximum_marks": question.maximum_marks,
                "responses": len(marks),
                "average_marks": round(sum(marks) / len(marks), 2) if marks else None,
                "average_percentage": (
                    round((sum(marks) / len(marks)) / question.maximum_marks * 100, 1)
                    if marks and question.maximum_marks else None
                ),
                "highest": max(marks) if marks else None,
                "lowest": min(marks) if marks else None,
            }
        )

    publication = active_publication(db, examination.id)
    return {
        "examination": {
            "id": str(examination.id),
            "title": examination.title,
            "title_hindi": examination.title_hindi,
            "status": examination.status,
            "semester": examination.semester,
            "academic_year": examination.academic_year,
            "maximum_marks": examination.maximum_marks,
            "passing_marks": examination.passing_marks,
            "subject_name": subject.name if subject else "",
            "subject_discipline": subject.discipline if subject else "",
            "college_name": college.name if college else "",
        },
        "summary": {
            "total_submissions": len(sheets),
            "completed_evaluations": completed,
            "pending_evaluations": pending,
            "average_marks": average,
            "average_percentage": (
                round(average / examination.maximum_marks * 100, 1)
                if examination.maximum_marks else 0.0
            ),
            "highest_marks": max(scored) if scored else None,
            "lowest_marks": min(scored) if scored else None,
            "manual_review_count": manual_reviews,
            "ai_override_count": ai_overrides,
            "manual_mark_entry_count": manual_mark_entries,
            "approved_sheets": sum(1 for r in per_student if r["approved"]),
            "results_published": publication is not None,
            "published_at": publication.published_at.isoformat() if publication else None,
        },
        "question_performance": question_performance,
        "students": per_student,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "note": (
            "Marks shown are as currently stored. Generating this report does "
            "not re-evaluate any answer."
        ),
    }
