"""Examination configuration endpoints (Phase 10)."""
from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    assert_same_college, get_current_user, get_request_context, require_teacher, scoped_query, tenant_college_id,
)
from app.core.config import get_settings
from app.core.errors import NotFoundError, ValidationError
from app.db.enums import DocumentKind, ExamStatus
from app.db.models import (
    AnswerSheet, Department, Examination, ExaminationDocument, MarkingRubric,
    Question, Subject, User,
)
from app.db.session import get_db
from app.schemas.common import OperationResult, Page
from app.schemas.examination import (
    DocumentOut, ExaminationCreate, ExaminationDetail, ExaminationOut,
    ExaminationUpdate, QuestionOut, QuestionsIn, RubricOut, RubricsIn,
)
from app.services import audit
from app.services.exam import examination_service
from app.services.exam.review_service import active_publication

router = APIRouter(tags=["examinations"])


def _load_exam(db: Session, examination_id: uuid.UUID, user: User) -> Examination:
    examination = db.get(Examination, examination_id)
    if examination is None:
        raise NotFoundError("Examination not found")
    assert_same_college(user, examination.college_id)
    return examination


def _question_payload(db: Session, examination_id: uuid.UUID) -> List[QuestionOut]:
    questions = db.scalars(
        select(Question)
        .where(Question.examination_id == examination_id)
        .order_by(Question.display_order, Question.question_number)
    ).all()
    rubrics = {
        r.question_id: r
        for r in db.scalars(
            select(MarkingRubric).where(
                MarkingRubric.examination_id == examination_id,
                MarkingRubric.is_current.is_(True),
            )
        ).all()
    }
    out: List[QuestionOut] = []
    for question in questions:
        item = QuestionOut.model_validate(question)
        rubric = rubrics.get(question.id)
        item.current_rubric = RubricOut.model_validate(rubric) if rubric else None
        out.append(item)
    return out


@router.post("/exams", response_model=ExaminationOut, status_code=201)
def create_examination(
    payload: ExaminationCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> Examination:
    subject = db.get(Subject, payload.subject_id)
    if subject is None:
        raise NotFoundError("Subject not found")
    assert_same_college(actor, subject.college_id)
    department = db.get(Department, payload.department_id)
    if department is None:
        raise NotFoundError("Department not found")
    assert_same_college(actor, department.college_id)
    if subject.department_id != department.id:
        raise ValidationError(
            f"Subject {subject.name!r} belongs to a different department"
        )
    if payload.passing_marks and payload.passing_marks > payload.maximum_marks:
        raise ValidationError("Passing marks cannot exceed the maximum marks")

    examination = Examination(
        college_id=subject.college_id,
        created_by=actor.id,
        status=ExamStatus.DRAFT.value,
        **payload.model_dump(),
    )
    db.add(examination)
    db.flush()
    audit.record(
        db, action="examination.created", entity_type="examination",
        entity_id=examination.id, actor=actor, college_id=examination.college_id,
        summary=f"Created examination {examination.title}",
        after_state={"title": examination.title, "maximum_marks": examination.maximum_marks},
        request_context=get_request_context(request),
    )
    db.commit()
    return examination


@router.get("/exams", response_model=Page[ExaminationOut])
def list_examinations(
    status: Optional[str] = None,
    subject_id: Optional[uuid.UUID] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page:
    stmt = scoped_query(select(Examination), Examination, user)
    if status:
        stmt = stmt.where(Examination.status == status)
    if subject_id:
        stmt = stmt.where(Examination.subject_id == subject_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(Examination.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return Page[ExaminationOut](
        items=[ExaminationOut.model_validate(r) for r in rows],
        total=total, page=page, page_size=page_size,
    )


@router.get("/exams/{examination_id}", response_model=ExaminationDetail)
def get_examination(
    examination_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ExaminationDetail:
    examination = _load_exam(db, examination_id, user)
    subject = db.get(Subject, examination.subject_id)
    department = db.get(Department, examination.department_id)
    documents = db.scalars(
        select(ExaminationDocument)
        .where(ExaminationDocument.examination_id == examination.id)
        .order_by(ExaminationDocument.kind, ExaminationDocument.version.desc())
    ).all()

    detail = ExaminationDetail.model_validate(examination)
    detail.subject_name = subject.name if subject else None
    detail.subject_discipline = subject.discipline if subject else None
    detail.department_name = department.name if department else None
    detail.questions = _question_payload(db, examination.id)
    detail.documents = [
        DocumentOut(
            **DocumentOut.model_validate(d).model_dump(exclude={"has_text_layer"}),
            has_text_layer=bool((d.extraction_metadata or {}).get("has_text_layer")),
        )
        for d in documents
    ]
    detail.readiness = examination_service.readiness_report(db, examination)
    detail.answer_sheet_count = db.scalar(
        select(func.count(AnswerSheet.id)).where(
            AnswerSheet.examination_id == examination.id
        )
    ) or 0
    detail.results_published = active_publication(db, examination.id) is not None
    return detail


@router.patch("/exams/{examination_id}", response_model=ExaminationOut)
def update_examination(
    examination_id: uuid.UUID,
    payload: ExaminationUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> Examination:
    examination = _load_exam(db, examination_id, actor)
    if examination.status not in (ExamStatus.DRAFT.value, ExamStatus.PENDING_APPROVAL.value):
        raise ValidationError(
            f"An examination in state {examination.status} cannot be edited"
        )
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(examination, field, value)
    db.commit()
    return examination


@router.post("/exams/{examination_id}/question-paper", response_model=DocumentOut, status_code=201)
async def upload_question_paper(
    examination_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> DocumentOut:
    return await _upload_document(
        examination_id, request, file, db, actor, DocumentKind.QUESTION_PAPER
    )


@router.post("/exams/{examination_id}/answer-key", response_model=DocumentOut, status_code=201)
async def upload_answer_key(
    examination_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> DocumentOut:
    return await _upload_document(
        examination_id, request, file, db, actor, DocumentKind.ANSWER_KEY
    )


@router.post("/exams/{examination_id}/marking-scheme", response_model=DocumentOut, status_code=201)
async def upload_marking_scheme(
    examination_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> DocumentOut:
    return await _upload_document(
        examination_id, request, file, db, actor, DocumentKind.MARKING_SCHEME
    )


async def _upload_document(
    examination_id: uuid.UUID,
    request: Request,
    file: UploadFile,
    db: Session,
    actor: User,
    kind: DocumentKind,
) -> DocumentOut:
    examination = _load_exam(db, examination_id, actor)
    data = await file.read()
    document = examination_service.attach_document(
        db,
        examination=examination,
        uploaded_by=actor,
        kind=kind,
        file_bytes=data,
        filename=file.filename or f"{kind.value}.pdf",
        declared_content_type=file.content_type or "application/octet-stream",
    )
    audit.record(
        db, action=f"examination.{kind.value}_uploaded",
        entity_type="examination_document", entity_id=document.id, actor=actor,
        college_id=examination.college_id,
        summary=f"Uploaded {kind.value} v{document.version}: {document.file_name}",
        request_context=get_request_context(request),
    )
    db.commit()
    out = DocumentOut.model_validate(document)
    out.has_text_layer = bool((document.extraction_metadata or {}).get("has_text_layer"))
    return out


@router.post("/exams/{examination_id}/extract-questions")
def extract_questions(
    examination_id: uuid.UUID,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> dict:
    """Draft a question list from the uploaded paper, for teacher review.

    The result is NOT saved: it is returned for the teacher to edit and submit
    through ``PUT /exams/{id}/questions``, which is what marks them verified.
    """
    examination = _load_exam(db, examination_id, actor)
    document = db.scalars(
        select(ExaminationDocument)
        .where(
            ExaminationDocument.examination_id == examination.id,
            ExaminationDocument.kind == DocumentKind.QUESTION_PAPER.value,
        )
        .order_by(ExaminationDocument.version.desc())
    ).first()
    if document is None:
        raise ValidationError(
            "Upload a question paper before extracting questions from it"
        )
    extracted = examination_service.extract_questions_from_paper(
        db, examination=examination, document=document, requested_by=actor
    )
    db.commit()
    return {
        "questions": [q.model_dump() for q in extracted.questions],
        "detected_total_marks": extracted.detected_total_marks,
        "declared_maximum_marks": examination.maximum_marks,
        "extraction_notes": extracted.extraction_notes,
        "extraction_confidence": extracted.extraction_confidence,
        "requires_teacher_review": True,
        "warning": (
            "These questions were extracted automatically and are a draft. "
            "Review and confirm them before approving the examination."
        ),
    }


@router.put("/exams/{examination_id}/questions", response_model=List[QuestionOut])
def set_questions(
    examination_id: uuid.UUID,
    payload: QuestionsIn,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> List[QuestionOut]:
    examination = _load_exam(db, examination_id, actor)
    examination_service.replace_questions(
        db,
        examination=examination,
        questions=[q.model_dump() for q in payload.questions],
        actor=actor,
        mark_verified=payload.mark_verified,
    )
    audit.record(
        db, action="examination.questions_updated", entity_type="examination",
        entity_id=examination.id, actor=actor, college_id=examination.college_id,
        summary=f"Set {len(payload.questions)} questions (verified={payload.mark_verified})",
        request_context=get_request_context(request),
    )
    db.commit()
    return _question_payload(db, examination.id)


@router.post("/exams/{examination_id}/rubrics", response_model=List[RubricOut])
def set_rubrics(
    examination_id: uuid.UUID,
    payload: RubricsIn,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> List[RubricOut]:
    examination = _load_exam(db, examination_id, actor)
    saved: List[MarkingRubric] = []
    for item in payload.rubrics:
        question = db.get(Question, item.question_id)
        if question is None or question.examination_id != examination.id:
            raise NotFoundError(f"Question {item.question_id} not found in this examination")
        saved.append(
            examination_service.upsert_rubric(
                db,
                question=question,
                criteria=[c.model_dump() for c in item.criteria],
                actor=actor,
                guidance=item.evaluation_guidance,
                negative_marking_rules=item.negative_marking_rules,
                approve=payload.approve,
            )
        )
    audit.record(
        db, action="examination.rubrics_configured", entity_type="examination",
        entity_id=examination.id, actor=actor, college_id=examination.college_id,
        summary=f"Configured {len(saved)} rubric(s), approved={payload.approve}",
        request_context=get_request_context(request),
    )
    db.commit()
    return [RubricOut.model_validate(r) for r in saved]


@router.get("/exams/{examination_id}/readiness")
def examination_readiness(
    examination_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    examination = _load_exam(db, examination_id, user)
    return examination_service.readiness_report(db, examination)


@router.post("/exams/{examination_id}/approve", response_model=ExaminationOut)
def approve_examination(
    examination_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_teacher),
) -> Examination:
    examination = _load_exam(db, examination_id, actor)
    examination_service.approve_examination(
        db, examination=examination, actor=actor,
        request_context=get_request_context(request),
    )
    db.commit()
    return examination
