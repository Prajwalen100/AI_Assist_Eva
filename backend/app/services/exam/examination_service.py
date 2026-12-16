"""Examination configuration (Phase 3A).

Covers question-paper and answer-key upload, question extraction for teacher
review, rubric versioning, and the approval gate that freezes a configuration
before any answer sheet is accepted.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import (
    AINotConfiguredError, ConflictError, NotFoundError, ValidationError,
    WorkflowStateError,
)
from app.core.logging import get_logger, log_event
from app.db.enums import (
    AIOperation, DocumentKind, ExamStatus, QuestionType,
)
from app.db.models import (
    AIUsageLog, Examination, ExaminationDocument, MarkingRubric, Question, User,
)
from app.schemas.evaluation import ExtractedQuestionPaper
from app.services import audit
from app.services.ai.base import LLMProvider, image_block, text_block
from app.services.ai.provider import get_ai_client
from app.services.ai.prompts import (
    QUESTION_EXTRACTION_PROMPT_VERSION, QUESTION_EXTRACTION_SYSTEM_PROMPT,
    build_question_extraction_message,
)
from app.services.exam.scoring import validate_question_marks
from app.services.ocr import document as doc
from app.services.storage import StorageProvider, build_key, compute_checksum, get_storage

logger = get_logger(__name__)

_EDITABLE_STATUSES = (ExamStatus.DRAFT.value, ExamStatus.PENDING_APPROVAL.value)


def _assert_editable(examination: Examination) -> None:
    if examination.status not in _EDITABLE_STATUSES:
        raise WorkflowStateError(
            f"Examination is {examination.status} and its configuration is "
            f"frozen. Create a new examination, or revoke the approval first.",
            details={"status": examination.status, "editable_in": list(_EDITABLE_STATUSES)},
        )


def rubric_content_hash(criteria: Sequence[Dict[str, Any]], guidance: Optional[str]) -> str:
    """Stable hash of a rubric's substance.

    Keys are sorted so two logically identical rubrics hash the same regardless
    of field order. Used as the prompt-cache key and as tamper evidence for
    "which rubric graded this answer".
    """
    payload = json.dumps(
        {"criteria": list(criteria), "guidance": guidance or ""},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ documents

def attach_document(
    db: Session,
    *,
    examination: Examination,
    uploaded_by: User,
    kind: DocumentKind,
    file_bytes: bytes,
    filename: str,
    declared_content_type: str,
    settings: Optional[Settings] = None,
    storage: Optional[StorageProvider] = None,
) -> ExaminationDocument:
    """Store a question paper / answer key / marking scheme.

    Re-uploading the same kind creates a new version rather than replacing the
    file, so what a teacher approved stays retrievable.
    """
    settings = settings or get_settings()
    storage = storage or get_storage(settings)
    _assert_editable(examination)

    content_type = doc.validate_upload(
        file_bytes,
        declared_content_type=declared_content_type,
        filename=filename,
        max_bytes=settings.max_upload_bytes,
        allowed_types=settings.allowed_upload_types,
    )

    previous = db.scalars(
        select(ExaminationDocument)
        .where(
            ExaminationDocument.examination_id == examination.id,
            ExaminationDocument.kind == kind.value,
        )
        .order_by(ExaminationDocument.version.desc())
    ).first()
    version = (previous.version + 1) if previous else 1

    key = build_key(
        college_id=examination.college_id,
        category=f"examination-documents/{kind.value}",
        filename=filename,
        examination_id=examination.id,
    )
    storage.put(key, file_bytes, content_type)

    page_count = (
        doc.count_pdf_pages(file_bytes) if content_type == doc.PDF_TYPE else 1
    )
    extracted_text = (
        doc.extract_pdf_text(file_bytes)
        if content_type == doc.PDF_TYPE and doc.pdf_has_text_layer(file_bytes)
        else None
    )

    record = ExaminationDocument(
        college_id=examination.college_id,
        examination_id=examination.id,
        uploaded_by=uploaded_by.id,
        kind=kind.value,
        version=version,
        file_name=filename,
        storage_key=key,
        content_type=content_type,
        size_bytes=len(file_bytes),
        checksum_sha256=compute_checksum(file_bytes),
        page_count=page_count,
        extracted_text=extracted_text,
        extraction_metadata={
            "has_text_layer": extracted_text is not None,
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    db.add(record)
    db.flush()
    log_event(
        logger, "examination_document_attached",
        exam=str(examination.id), kind=kind.value, version=version,
        pages=page_count, text_layer=extracted_text is not None,
    )
    return record


def extract_questions_from_paper(
    db: Session,
    *,
    examination: Examination,
    document: ExaminationDocument,
    requested_by: Optional[User] = None,
    client: Optional[LLMProvider] = None,
    settings: Optional[Settings] = None,
    storage: Optional[StorageProvider] = None,
    max_pages: int = 6,
) -> ExtractedQuestionPaper:
    """Draft a question list from an uploaded paper, for teacher review.

    The output is explicitly a draft: every question it creates is written with
    ``is_teacher_verified = False`` and the examination cannot be approved until
    a human confirms them.
    """
    settings = settings or get_settings()
    storage = storage or get_storage(settings)
    client = client or get_ai_client()
    client.require_configured("Automatic question extraction")

    from app.db.models import Subject

    subject = db.get(Subject, examination.subject_id)
    data = storage.get(document.storage_key)

    content: List[Dict[str, Any]] = []
    if document.extracted_text:
        # A digital paper needs no vision pass at all.
        content.append(
            text_block(
                build_question_extraction_message(
                    subject_name=subject.name if subject else "",
                    discipline=subject.discipline if subject else "sociology",
                    declared_maximum_marks=examination.maximum_marks,
                    document_text=document.extracted_text[:60000],
                )
            )
        )
    else:
        if document.content_type == doc.PDF_TYPE:
            for page in doc.render_pdf_pages(
                data, dpi=150, max_pages=settings.MAX_PAGES_PER_SHEET,
                last_page=max_pages,
            ):
                content.append(image_block(page.image_bytes, "image/png"))
        else:
            content.append(image_block(data, document.content_type))
        content.append(
            text_block(
                build_question_extraction_message(
                    subject_name=subject.name if subject else "",
                    discipline=subject.discipline if subject else "sociology",
                    declared_maximum_marks=examination.maximum_marks,
                )
            )
        )

    call = client.call_structured(
        system_prompt=QUESTION_EXTRACTION_SYSTEM_PROMPT,
        user_content=content,
        response_model=ExtractedQuestionPaper,
        operation=AIOperation.QUESTION_EXTRACTION.value,
        prompt_version=QUESTION_EXTRACTION_PROMPT_VERSION,
        cache_system_prompt=False,
    )

    db.add(
        AIUsageLog(
            college_id=examination.college_id,
            examination_id=examination.id,
            **{
                k: v for k, v in call.usage_log_fields().items() if k != "operation"
            },
            operation=AIOperation.QUESTION_EXTRACTION.value,
        )
    )
    db.flush()

    if not call.success or call.parsed is None:
        raise ValidationError(
            f"Question extraction failed ({call.error_code}). Enter the "
            f"questions manually, or try again.",
            details={"error": call.error_message},
        )
    return call.parsed


def replace_questions(
    db: Session,
    *,
    examination: Examination,
    questions: Sequence[Dict[str, Any]],
    actor: User,
    mark_verified: bool = False,
) -> List[Question]:
    """Replace the question list wholesale (draft examinations only)."""
    _assert_editable(examination)

    existing = db.scalars(
        select(Question).where(Question.examination_id == examination.id)
    ).all()
    if any(q.is_teacher_verified for q in existing) and not mark_verified:
        logger.info(
            "replacing_verified_questions exam=%s count=%s",
            examination.id, len(existing),
        )
    for question in existing:
        db.delete(question)
    db.flush()

    created: List[Question] = []
    parents: Dict[str, Question] = {}

    for index, payload in enumerate(questions):
        number = str(payload.get("question_number") or "").strip()
        if not number:
            raise ValidationError(f"Question at position {index + 1} has no number")
        try:
            question_type = QuestionType(
                str(payload.get("question_type") or QuestionType.SHORT_ANSWER.value)
            )
        except ValueError:
            question_type = QuestionType.SHORT_ANSWER

        parent_number = payload.get("parent_question_number")
        parent = parents.get(str(parent_number)) if parent_number else None

        question = Question(
            college_id=examination.college_id,
            examination_id=examination.id,
            parent_question_id=parent.id if parent else None,
            question_number=number,
            display_order=int(payload.get("display_order", index)),
            question_type=question_type.value,
            question_text=str(payload.get("question_text") or "").strip(),
            question_text_hindi=payload.get("question_text_hindi") or None,
            maximum_marks=float(payload.get("maximum_marks") or 0),
            is_optional=bool(payload.get("is_optional")),
            option_group=(payload.get("option_group") or None),
            choose_count=payload.get("choose_count"),
            expected_word_count=payload.get("expected_word_count"),
            model_answer=payload.get("model_answer"),
            expected_concepts=list(payload.get("expected_concepts") or []),
            acceptable_alternatives=list(payload.get("acceptable_alternatives") or []),
            is_teacher_verified=mark_verified,
        )
        if not question.question_text:
            raise ValidationError(f"Question {number} has no text")
        db.add(question)
        db.flush()
        parents[number] = question
        created.append(question)

    log_event(
        logger, "questions_replaced",
        exam=str(examination.id), count=len(created), verified=mark_verified,
    )
    return created


# -------------------------------------------------------------------- rubrics

def upsert_rubric(
    db: Session,
    *,
    question: Question,
    criteria: Sequence[Dict[str, Any]],
    actor: User,
    guidance: Optional[str] = None,
    negative_marking_rules: Optional[Dict[str, Any]] = None,
    approve: bool = True,
) -> MarkingRubric:
    """Create the next version of a question's rubric.

    Rubrics are append-only. Editing an approved rubric produces version n+1
    and demotes the previous row, so an evaluation's ``rubric_version`` always
    resolves to the exact text that produced its mark.
    """
    if not criteria:
        raise ValidationError(
            f"Question {question.question_number}: a rubric needs at least one criterion"
        )

    cleaned: List[Dict[str, Any]] = []
    seen: set = set()
    total = 0.0
    for index, raw in enumerate(criteria):
        name = str(raw.get("criterion") or "").strip()
        if not name:
            raise ValidationError(
                f"Question {question.question_number}: criterion {index + 1} has no name"
            )
        if name in seen:
            raise ValidationError(
                f"Question {question.question_number}: duplicate criterion {name!r}"
            )
        seen.add(name)
        marks = float(raw.get("maximum_marks") or 0)
        if marks < 0:
            raise ValidationError(f"Criterion {name!r}: marks cannot be negative")
        total += marks
        cleaned.append(
            {
                "criterion": name,
                "maximum_marks": marks,
                "expected_points": list(raw.get("expected_points") or []),
                "keywords": list(raw.get("keywords") or []),
                "guidance": raw.get("guidance") or "",
            }
        )

    if abs(total - question.maximum_marks) > 0.011:
        raise ValidationError(
            f"Question {question.question_number}: rubric criteria total {total} "
            f"but the question is worth {question.maximum_marks}",
            details={
                "criteria_total": total,
                "question_maximum_marks": question.maximum_marks,
            },
        )

    previous = db.scalars(
        select(MarkingRubric)
        .where(MarkingRubric.question_id == question.id)
        .order_by(MarkingRubric.version.desc())
    ).all()
    for row in previous:
        row.is_current = False
    version = (previous[0].version + 1) if previous else 1

    rubric = MarkingRubric(
        college_id=question.college_id,
        examination_id=question.examination_id,
        question_id=question.id,
        version=version,
        is_current=True,
        total_marks=question.maximum_marks,
        criteria=cleaned,
        negative_marking_rules=negative_marking_rules or {},
        evaluation_guidance=guidance,
        approved_by=actor.id if approve else None,
        approved_at=datetime.now(timezone.utc) if approve else None,
        content_hash=rubric_content_hash(cleaned, guidance),
    )
    db.add(rubric)
    db.flush()
    log_event(
        logger, "rubric_saved",
        question=question.question_number, version=version,
        criteria=len(cleaned), approved=approve,
    )
    return rubric


# ------------------------------------------------------------------- approval

def approve_examination(
    db: Session,
    *,
    examination: Examination,
    actor: User,
    request_context: Optional[Dict[str, Any]] = None,
) -> Examination:
    """Freeze an examination configuration so uploads can begin.

    Enforces the Phase 3 consistency rules: a verified question list, marks
    that reconcile with the examination maximum, and a current approved rubric
    for every question that will be graded.
    """
    if examination.status == ExamStatus.APPROVED.value:
        raise ConflictError("This examination is already approved")
    if examination.status not in _EDITABLE_STATUSES:
        raise WorkflowStateError(
            f"An examination in state {examination.status} cannot be approved",
            details={"status": examination.status},
        )

    questions = db.scalars(
        select(Question)
        .where(Question.examination_id == examination.id)
        .order_by(Question.display_order)
    ).all()
    problems: List[str] = []

    if not questions:
        problems.append("No questions are configured.")

    unverified = [q.question_number for q in questions if not q.is_teacher_verified]
    if unverified:
        problems.append(
            "These questions have not been confirmed by a teacher: "
            + ", ".join(unverified)
        )

    ok, mark_errors = validate_question_marks(questions, examination.maximum_marks)
    problems.extend(mark_errors)

    gradable = [q for q in questions if q.parent_question_id is None]
    rubrics = {
        r.question_id: r
        for r in db.scalars(
            select(MarkingRubric).where(
                MarkingRubric.examination_id == examination.id,
                MarkingRubric.is_current.is_(True),
            )
        ).all()
    }
    missing_rubrics = [
        q.question_number for q in gradable if q.id not in rubrics
    ]
    if missing_rubrics:
        problems.append(
            "No marking rubric configured for: " + ", ".join(missing_rubrics)
        )
    unapproved_rubrics = [
        q.question_number
        for q in gradable
        if q.id in rubrics and rubrics[q.id].approved_by is None
    ]
    if unapproved_rubrics:
        problems.append(
            "Marking rubric not yet approved for: " + ", ".join(unapproved_rubrics)
        )

    if not db.scalars(
        select(ExaminationDocument).where(
            ExaminationDocument.examination_id == examination.id,
            ExaminationDocument.kind == DocumentKind.QUESTION_PAPER.value,
        )
    ).first():
        problems.append("No question paper has been uploaded.")

    if problems:
        raise ValidationError(
            "This examination is not ready for approval.",
            details={"problems": problems},
        )

    examination.status = ExamStatus.APPROVED.value
    examination.approved_by = actor.id
    examination.approved_at = datetime.now(timezone.utc)
    examination.approved_config_version += 1
    db.flush()

    audit.record(
        db,
        action="examination.approved",
        entity_type="examination",
        entity_id=examination.id,
        actor=actor,
        college_id=examination.college_id,
        summary=(
            f"Approved with {len(gradable)} questions totalling "
            f"{examination.maximum_marks} marks"
        ),
        after_state={
            "status": examination.status,
            "config_version": examination.approved_config_version,
        },
        request_context=request_context,
    )
    log_event(
        logger, "examination_approved",
        exam=str(examination.id), questions=len(gradable), actor=str(actor.id),
    )
    return examination


def readiness_report(db: Session, examination: Examination) -> Dict[str, Any]:
    """Non-mutating version of the approval checks, for the UI checklist."""
    questions = db.scalars(
        select(Question).where(Question.examination_id == examination.id)
    ).all()
    gradable = [q for q in questions if q.parent_question_id is None]
    rubrics = {
        r.question_id: r
        for r in db.scalars(
            select(MarkingRubric).where(
                MarkingRubric.examination_id == examination.id,
                MarkingRubric.is_current.is_(True),
            )
        ).all()
    }
    marks_ok, mark_errors = validate_question_marks(
        questions, examination.maximum_marks
    ) if questions else (False, ["No questions are configured."])

    has_paper = bool(
        db.scalars(
            select(ExaminationDocument).where(
                ExaminationDocument.examination_id == examination.id,
                ExaminationDocument.kind == DocumentKind.QUESTION_PAPER.value,
            )
        ).first()
    )
    has_key = bool(
        db.scalars(
            select(ExaminationDocument).where(
                ExaminationDocument.examination_id == examination.id,
                ExaminationDocument.kind == DocumentKind.ANSWER_KEY.value,
            )
        ).first()
    )

    checks = [
        {
            "key": "question_paper",
            "label": "Question paper uploaded",
            "passed": has_paper,
            "detail": None if has_paper else "Upload the question paper",
        },
        {
            "key": "answer_key",
            "label": "Answer key uploaded",
            "passed": has_key,
            "optional": True,
            "detail": None if has_key else "Recommended, not required",
        },
        {
            "key": "questions",
            "label": f"{len(gradable)} question(s) configured",
            "passed": bool(gradable),
            "detail": None if gradable else "Add or extract the question list",
        },
        {
            "key": "questions_verified",
            "label": "Questions confirmed by a teacher",
            "passed": bool(questions) and all(q.is_teacher_verified for q in questions),
            "detail": ", ".join(
                q.question_number for q in questions if not q.is_teacher_verified
            ) or None,
        },
        {
            "key": "marks_consistent",
            "label": f"Question marks total {examination.maximum_marks}",
            "passed": marks_ok,
            "detail": "; ".join(mark_errors) or None,
        },
        {
            "key": "rubrics",
            "label": "Approved marking rubric for every question",
            "passed": bool(gradable)
            and all(
                q.id in rubrics and rubrics[q.id].approved_by is not None
                for q in gradable
            ),
            "detail": ", ".join(
                q.question_number for q in gradable
                if q.id not in rubrics or rubrics[q.id].approved_by is None
            ) or None,
        },
    ]
    required = [c for c in checks if not c.get("optional")]
    return {
        "status": examination.status,
        "ready_for_approval": all(c["passed"] for c in required),
        "checks": checks,
        "question_count": len(gradable),
        "configured_marks": sum(
            q.maximum_marks for q in gradable if not q.is_optional
        ),
    }
