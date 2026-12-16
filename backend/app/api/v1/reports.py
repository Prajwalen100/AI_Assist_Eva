"""Results, reports and exports (Phase 13)."""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    assert_same_college, get_current_user, require_teacher,
)
from app.core.errors import NotFoundError, ResultsNotPublishedError
from app.db.models import AnswerSheet, Examination, Student, User
from app.db.session import get_db
from app.services.exam.review_service import active_publication
from app.services.exam.scoring import compute_sheet_totals
from app.services.reports import builder, excel, pdf

router = APIRouter(tags=["reports"])


def _load_exam(db: Session, examination_id: uuid.UUID, user: User) -> Examination:
    examination = db.get(Examination, examination_id)
    if examination is None:
        raise NotFoundError("Examination not found")
    assert_same_college(user, examination.college_id)
    return examination


@router.get("/exams/{examination_id}/results")
def examination_results(
    examination_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    examination = _load_exam(db, examination_id, user)
    stmt = select(AnswerSheet).where(AnswerSheet.examination_id == examination.id)

    publication = active_publication(db, examination.id)
    rows = []
    for sheet in db.scalars(stmt).all():
        totals = compute_sheet_totals(db, sheet)
        student = db.get(Student, sheet.student_id)
        rows.append(
            {
                "answer_sheet_id": str(sheet.id),
                "roll_number": student.roll_number if student else None,
                "student_name": student.full_name if student else None,
                "student_name_hindi": student.full_name_hindi if student else None,
                "total_awarded": totals.total_awarded,
                "total_maximum": totals.total_maximum,
                "percentage": totals.percentage,
                "status": sheet.status,
                "teacher_remarks": sheet.teacher_remarks,
            }
        )
    rows.sort(key=lambda r: r["roll_number"] or "")
    return {
        "examination_id": str(examination.id),
        "examination_title": examination.title,
        "maximum_marks": examination.maximum_marks,
        "passing_marks": examination.passing_marks,
        "results_published": publication is not None,
        "published_at": publication.published_at.isoformat() if publication else None,
        "results": rows,
    }


@router.get("/exams/{examination_id}/report")
def examination_report(
    examination_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> dict:
    """Teacher report as JSON, for the dashboard."""
    examination = _load_exam(db, examination_id, user)
    return builder.build_examination_report(db, examination)


@router.get("/exams/{examination_id}/export")
def export_examination(
    examination_id: uuid.UUID,
    format: str = Query(default="xlsx", pattern="^(xlsx|pdf)$"),
    db: Session = Depends(get_db),
    user: User = Depends(require_teacher),
) -> Response:
    """Download the examination report as Excel or PDF."""
    examination = _load_exam(db, examination_id, user)
    data = builder.build_examination_report(db, examination)
    safe_title = "".join(
        c if c.isalnum() or c in "-_" else "-" for c in examination.title
    )[:60]

    if format == "pdf":
        content = pdf.render_examination_report(data)
        media_type = "application/pdf"
        filename = f"{safe_title}-report.pdf"
    else:
        content = excel.render_examination_workbook(data)
        media_type = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        filename = f"{safe_title}-results.xlsx"

    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/answer-sheets/{sheet_id}/marksheet")
def student_marksheet(
    sheet_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    """Individual marksheet PDF.

    A teacher may download one before publication; it is watermarked
    PROVISIONAL so an internal copy cannot pass as a declared result. A student
    gets nothing at all until publication.
    """
    sheet = db.get(AnswerSheet, sheet_id)
    if sheet is None:
        raise NotFoundError("Answer sheet not found")
    assert_same_college(user, sheet.college_id)

    examination = db.get(Examination, sheet.examination_id)
    report = builder.build_student_report(db, sheet)
    content = pdf.render_student_marksheet(report)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'attachment; filename="marksheet-{report.roll_number}.pdf"'
            )
        },
    )


@router.get("/answer-sheets/{sheet_id}/report")
def student_report_json(
    sheet_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    sheet = db.get(AnswerSheet, sheet_id)
    if sheet is None:
        raise NotFoundError("Answer sheet not found")
    assert_same_college(user, sheet.college_id)
    examination = db.get(Examination, sheet.examination_id)
    report = builder.build_student_report(db, sheet)
    return {
        "college_name": report.college_name,
        "student_name": report.student_name,
        "student_name_hindi": report.student_name_hindi,
        "roll_number": report.roll_number,
        "examination_title": report.examination_title,
        "subject_name": report.subject_name,
        "semester": report.semester,
        "maximum_marks": report.maximum_marks,
        "total_awarded": report.total_awarded,
        "percentage": report.percentage,
        "passing_marks": report.passing_marks,
        "result_status": report.result_status,
        "teacher_remarks": report.teacher_remarks,
        "published_at": report.published_at.isoformat() if report.published_at else None,
        "approved_by_name": report.approved_by_name,
        "is_provisional": report.is_provisional,
        "questions": report.questions,
    }
