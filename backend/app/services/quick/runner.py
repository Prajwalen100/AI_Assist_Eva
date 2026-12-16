"""Simple mode: upload, mark, approve.

The whole product in one call. A teacher uploads a question paper and an
answer script - or one PDF holding both - and gets back a per-question
verdict with marks they can change and approve.

WHY THIS REUSES THE EXISTING TABLES
    It would be quicker to write results into a new table of its own. It
    would also mean a second, parallel definition of what a mark is, with its
    own history, its own approval, and its own audit gap. Instead this
    creates the same rows the full workflow creates - Examination, Question,
    MarkingRubric, AnswerSheet, StudentAnswer, Evaluation - and lets the
    tested code own them. The teacher never sees that machinery; they see one
    page. But an amended mark still writes a new Evaluation row, approval
    still goes through the same gate, and the audit trail is still complete.

WHAT IS DIFFERENT FROM THE FULL WORKFLOW
    There is no teacher-authored rubric. The model derives the expected
    points from the question itself, so the arithmetic defence is the schema
    in app/schemas/quick.py plus the clamps here - not a rubric comparison.
    That is weaker, and it is why every grade carries its evidence and why
    the teacher sees the mark before it counts.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import ValidationError
from app.core.logging import get_logger, log_event
from app.db.enums import (
    EvaluationSource, EvaluationStatus, ExamStatus, JobStatus, JobType,
    QuestionType, SheetStatus,
)
from app.db.models import (
    AIJob, AnswerSheet, Department, Evaluation, Examination, Question,
    ScoreComponent, Student, StudentAnswer, Subject, User,
)
from app.schemas.quick import ExtractedAnswer, ExtractedQuestion
from app.schemas.quick import ExtractionResponse, GradeResponse
from app.services.ai.base import LLMProvider, image_block, text_block
from app.services.ai.model_registry import estimate_cost_usd  # noqa: F401
from app.services.ai.prompts.quick_prompt import (
    QUICK_EXTRACT_PROMPT_VERSION, QUICK_EXTRACT_SYSTEM_PROMPT,
    QUICK_GRADE_PROMPT_VERSION, QUICK_GRADE_SYSTEM_PROMPT,
    build_extract_user_message, build_grade_user_message,
)
from app.services.ai.provider import get_ai_client
from app.services.quick.calibration import build_calibration_note
from app.services.storage import get_storage

logger = get_logger(__name__)

#: Pages sent to the model in ONE call.
#:
#: Extraction transcribes verbatim, so the response grows with the input. A
#: whole answer book in a single call overruns any output ceiling and comes
#: back truncated - which is how a 30-page script gets marked on the first
#: few pages. Small batches keep every response well inside the limit, and
#: the results are merged afterwards.
PAGES_PER_CALL = 3

#: A guard against a mis-upload (someone's dissertation, a 400-page scan),
#: not a capability limit. Exceeding it is REPORTED, never silently obeyed:
#: pages dropped without saying so would produce confidently wrong marks.
MAX_PAGES = 60

#: Output ceiling per extraction call. AI_MAX_TOKENS is sized for marking one
#: answer; transcription needs far more room, and the vision model allows
#: 393k. This is generous per batch and still far below the model's limit.
EXTRACT_MAX_TOKENS_PER_PAGE = 8000

#: Used only when the paper shows no mark allocation at all. Stated here so
#: that an invented total is impossible: the model is told to return null,
#: and this is what null becomes.
DEFAULT_MARKS_PER_QUESTION = 10.0

# The accepted types come from ALLOWED_UPLOAD_TYPES so simple mode and the
# rest of the platform cannot disagree about what a valid upload is.


@dataclass
class UploadedDocument:
    filename: str
    content_type: str
    data: bytes


# --------------------------------------------------------------- page images


def _image_blocks(pages: Sequence[bytes]) -> List[Dict[str, Any]]:
    # image_block takes RAW bytes: each provider base64-encodes into its own
    # wire format. Pre-encoding here would double-encode on DeepSeek.
    return [image_block(page, "image/png") for page in pages]


# ------------------------------------------------------------------ extraction

def _merge(into: ExtractionResponse, extra: ExtractionResponse) -> None:
    """Fold one batch's result into the running one.

    Two things matter here. A question seen twice (its text repeated on a
    continuation page) must not become two questions. And an answer that runs
    across a page break arrives as two fragments under the same number, which
    have to be joined in order rather than one replacing the other - losing
    the second half of an answer would quietly cost the student marks.
    """
    seen = {q.number for q in into.questions}
    for question in extra.questions:
        if question.number not in seen:
            into.questions.append(question)
            seen.add(question.number)

    by_number = {a.question_number: a for a in into.answers if a.question_number}
    for answer in extra.answers:
        existing = by_number.get(answer.question_number) if answer.question_number else None
        if existing is None:
            into.answers.append(answer)
            if answer.question_number:
                by_number[answer.question_number] = answer
        else:
            # Continuation of the same answer: append, keep the lower
            # confidence (the worse-read half is the honest figure).
            existing.text = f"{existing.text}\n{answer.text}".strip()
            existing.confidence = min(existing.confidence, answer.confidence)
            existing.is_illegible = existing.is_illegible or answer.is_illegible


# -------------------------------------------------------------------- grading

def _grade_one(
    *,
    client: LLMProvider,
    question: Question,
    calibration: Optional[str] = None,
    answer_text: str,
    confidence: Optional[float],
    subject_hint: Optional[str],
    language: Optional[str] = None,
) -> Tuple[Optional[GradeResponse], Optional[str]]:
    call = client.call_structured(
        # The calibration note is appended to the SYSTEM prompt, not the
        # user message: it is standing instruction about how this examiner
        # marks, not part of the answer being marked.
        system_prompt=QUICK_GRADE_SYSTEM_PROMPT + (calibration or ""),
        user_content=build_grade_user_message(
            question_number=question.question_number,
            question_text=question.question_text_hindi or question.question_text,
            maximum_marks=question.maximum_marks,
            answer_text=answer_text,
            transcription_confidence=confidence,
            subject_hint=subject_hint,
            language=language,
        ),
        response_model=GradeResponse,
        operation="quick_grade",
        prompt_version=QUICK_GRADE_PROMPT_VERSION,
    )
    if not call.success or call.parsed is None:
        return None, call.error_message or call.error_code
    return call.parsed, None


def _clamp(grade: GradeResponse, question: Question) -> Tuple[float, List[str]]:
    """Never let a returned number exceed the question it belongs to.

    Pydantic has already checked the response is internally consistent. This
    checks it against external truth - the marks the question is actually
    worth - which the model does not get to decide.
    """
    warnings: List[str] = []
    awarded = float(grade.awarded_marks)
    if grade.maximum_marks != question.maximum_marks:
        warnings.append(
            f"Q{question.question_number}: model used a maximum of "
            f"{grade.maximum_marks}, the paper says {question.maximum_marks}"
        )
    if awarded > question.maximum_marks:
        warnings.append(
            f"Q{question.question_number}: model awarded {awarded} of "
            f"{question.maximum_marks}; capped"
        )
        awarded = question.maximum_marks
    return round(awarded, 2), warnings


# -------------------------------------------------------- scaffolding records

def _placeholder_context(db: Session, user: User) -> Tuple[Department, Subject, Student]:
    """The minimum structure the shared tables require.

    Simple mode has no department or student registry, but the schema does -
    so one hidden row of each is reused for every quick run by this college.
    They are invisible in the UI and exist only to keep the real tables the
    shape the rest of the code expects.
    """
    department = db.scalars(
        select(Department).where(
            Department.college_id == user.college_id,
            Department.code == "QUICK",
        )
    ).first()
    if department is None:
        department = Department(
            college_id=user.college_id, name="Quick evaluation",
            code="QUICK", is_active=True,
        )
        db.add(department)
        db.flush()

    subject = db.scalars(
        select(Subject).where(
            Subject.college_id == user.college_id, Subject.code == "QUICK"
        )
    ).first()
    if subject is None:
        subject = Subject(
            college_id=user.college_id, department_id=department.id,
            name="Quick evaluation", code="QUICK",
            discipline="sociology", semester=1,
        )
        db.add(subject)
        db.flush()

    student = db.scalars(
        select(Student).where(
            Student.college_id == user.college_id,
            Student.roll_number == "QUICK-ANON",
        )
    ).first()
    if student is None:
        student = Student(
            college_id=user.college_id, department_id=department.id,
            roll_number="QUICK-ANON", full_name="Uploaded script",
            semester=1, is_active=True,
        )
        db.add(student)
        db.flush()
    return department, subject, student


def _store_file(
    document: UploadedDocument,
    *,
    examination_id: uuid.UUID,
    user: User,
    label: str,
    settings: Settings,
) -> str:
    """Write an upload to storage and return its key."""
    storage = get_storage(settings)
    key = (
        f"colleges/{user.college_id}/quick/{examination_id}/"
        f"{label}/{uuid.uuid4().hex[:8]}-{document.filename}"
    )
    storage.put(key, document.data, document.content_type)
    return key


def _store_sheet(
    db: Session,
    *,
    examination: Examination,
    student: Student,
    user: User,
    document: UploadedDocument,
    page_count: int,
    settings: Settings,
) -> AnswerSheet:
    """Persist the upload so the original is always retrievable.

    Phase 4's rule holds in simple mode too: the file the teacher uploaded is
    written once and never modified, so the marks can always be checked
    against what was actually submitted.
    """
    import hashlib

    checksum = hashlib.sha256(document.data).hexdigest()
    key = _store_file(
        document, examination_id=examination.id, user=user,
        label="original", settings=settings,
    )

    sheet = AnswerSheet(
        college_id=user.college_id,
        examination_id=examination.id,
        student_id=student.id,
        uploaded_by=user.id,
        original_file_name=document.filename,
        storage_key=key,
        content_type=document.content_type,
        size_bytes=len(document.data),
        checksum_sha256=checksum,
        page_count=page_count,
        status=SheetStatus.EVALUATING.value,
    )
    db.add(sheet)
    db.flush()
    return sheet


# ------------------------------------------------------------------- the call

# ----------------------------------------------------------------- phase 1

def start_run(
    db: Session,
    *,
    user: User,
    answers_document: UploadedDocument,
    questions_document: Optional[UploadedDocument] = None,
    combined: bool = False,
    title: Optional[str] = None,
    settings: Optional[Settings] = None,
    client: Optional[LLMProvider] = None,
) -> AIJob:
    """Accept the upload and plan the work. Makes no model calls.

    Returns immediately with a job the caller then advances one step at a
    time, so a 58-page booklet reports progress instead of holding one
    request open for half an hour and failing silently if anything gives up.
    """
    settings = settings or get_settings()
    client = client or get_ai_client()
    client.require_configured("Evaluation")

    allowed = set(settings.allowed_upload_types)
    for document in filter(None, (answers_document, questions_document)):
        if document.content_type not in allowed:
            raise ValidationError(
                f"{document.filename}: only PDF, JPEG and PNG are accepted.",
                details={
                    "content_type": document.content_type,
                    "allowed": sorted(allowed),
                },
            )
        if len(document.data) > settings.max_upload_bytes:
            raise ValidationError(
                f"{document.filename} is larger than "
                f"{settings.MAX_UPLOAD_MB} MB."
            )

    if not combined and questions_document is None:
        raise ValidationError(
            "Upload a question paper, or choose the one-file option."
        )

    # Count pages now so the progress bar knows its length, and so an
    # oversized document is refused before anything is stored.
    answer_page_count = _page_count(answers_document)
    question_page_count = (
        _page_count(questions_document) if questions_document else 0
    )

    department, subject, student = _placeholder_context(db, user)
    examination = Examination(
        college_id=user.college_id,
        department_id=department.id,
        subject_id=subject.id,
        created_by=user.id,
        title=title or answers_document.filename,
        semester=1,
        academic_year="",
        # A placeholder: the real total is only known once the questions
        # have been read. The schema requires a positive value (an
        # examination worth nothing is meaningless), so 1.0 stands in and
        # _materialise overwrites it. The run is never shown as a result
        # while it is still in the extract phase, so this is never read.
        maximum_marks=1.0,
        passing_marks=0.4,
        status=ExamStatus.EVALUATING.value,
    )
    db.add(examination)
    db.flush()

    sheet = _store_sheet(
        db, examination=examination, student=student, user=user,
        document=answers_document, page_count=answer_page_count,
        settings=settings,
    )
    question_key = None
    if questions_document is not None:
        question_key = _store_file(
            questions_document, examination_id=examination.id,
            user=user, label="question-paper", settings=settings,
        )

    batches = _batch_count(answer_page_count) + (
        _batch_count(question_page_count) if question_page_count else 0
    )
    job = AIJob(
        college_id=user.college_id,
        examination_id=examination.id,
        answer_sheet_id=sheet.id,
        requested_by=user.id,
        job_type=JobType.EVALUATION.value,
        status=JobStatus.RUNNING.value,
        total_units=batches,          # grading units are added once known
        completed_units=0,
        started_at=datetime.now(timezone.utc),
        payload={
            "phase": "extract",
            "combined": combined,
            "answer_key": sheet.storage_key,
            "answer_pages": answer_page_count,
            "question_key": question_key,
            "question_pages": question_page_count,
            "batch": 0,
            "extract_batches": batches,
            "questions": [],
            "answers": [],
            "warnings": [],
        },
        result={},
    )
    db.add(job)
    db.flush()
    log_event(
        logger, "quick_run_started", examination=str(examination.id),
        pages=answer_page_count + question_page_count, batches=batches,
    )
    return job


# ----------------------------------------------------------------- phase 2

def step_run(
    db: Session,
    job: AIJob,
    *,
    settings: Optional[Settings] = None,
    client: Optional[LLMProvider] = None,
) -> Dict[str, Any]:
    """Advance the run by exactly one unit of work.

    One page batch, or one question. Each call is a few seconds, so the
    caller can show real progress and nothing times out.
    """
    settings = settings or get_settings()
    client = client or get_ai_client()
    payload = dict(job.payload or {})
    phase = payload.get("phase", "extract")

    if phase == "extract":
        outcome = _step_extract(db, job, payload, client=client, settings=settings)
    elif phase == "grade":
        outcome = _step_grade(db, job, payload, client=client, settings=settings)
    else:
        outcome = {"phase": "done", "label": "Finished"}

    job.payload = payload
    total = job.total_units or 1
    job.progress_percent = min(100, round(job.completed_units / total * 100))
    if outcome.get("phase") == "done":
        job.status = JobStatus.SUCCEEDED.value
        job.finished_at = datetime.now(timezone.utc)
        job.progress_percent = 100
    db.flush()

    return {
        "phase": outcome.get("phase", phase),
        "label": outcome.get("label", ""),
        "completed": job.completed_units,
        "total": job.total_units or 0,
        "percent": job.progress_percent,
        "done": outcome.get("phase") == "done",
        "warnings": payload.get("warnings", []),
    }


def _step_extract(
    db: Session,
    job: AIJob,
    payload: Dict[str, Any],
    *,
    client: LLMProvider,
    settings: Settings,
) -> Dict[str, Any]:
    """Read one batch of pages."""
    index = payload["batch"]
    answer_batches = _batch_count(payload["answer_pages"])

    if index < answer_batches:
        key, offset, expect = (
            payload["answer_key"],
            index * PAGES_PER_CALL,
            "both" if payload["combined"] else "answers",
        )
        total_pages = payload["answer_pages"]
        name = "answer sheet"
    else:
        question_index = index - answer_batches
        key, offset, expect = (
            payload["question_key"],
            question_index * PAGES_PER_CALL,
            "questions",
        )
        total_pages = payload["question_pages"]
        name = "question paper"

    pages = _render_range(key, offset, PAGES_PER_CALL, settings)
    parsed = _extract_batch(
        client=client, pages=pages, expect=expect,
        first_page=offset + 1, total_pages=total_pages, filename=name,
    )

    # Merge into the running result held on the job.
    merged = ExtractionResponse(
        questions=[ExtractedQuestion(**q) for q in payload["questions"]],
        answers=[ExtractedAnswer(**a) for a in payload["answers"]],
        notes="",
    )
    _merge(merged, parsed)
    payload["questions"] = [q.model_dump() for q in merged.questions]
    payload["answers"] = [a.model_dump() for a in merged.answers]

    payload["batch"] = index + 1
    job.completed_units += 1

    last = offset + len(pages)
    label = f"Reading {name}, pages {offset + 1}\u2013{last} of {total_pages}"

    if payload["batch"] >= payload["extract_batches"]:
        _materialise(db, job, payload)
        return {"phase": "grade", "label": "Questions found. Marking\u2026"}
    return {"phase": "extract", "label": label}


def _materialise(db: Session, job: AIJob, payload: Dict[str, Any]) -> None:
    """Turn the extraction into Question and StudentAnswer rows."""
    questions = [ExtractedQuestion(**q) for q in payload["questions"]]
    answers = [ExtractedAnswer(**a) for a in payload["answers"]]
    warnings: List[str] = list(payload.get("warnings", []))

    if not questions:
        raise ValidationError(
            "No questions could be read from that document. Check the scan "
            "is legible, or upload the question paper separately."
        )

    examination = db.get(Examination, job.examination_id)
    total_maximum = sum(
        q.maximum_marks or DEFAULT_MARKS_PER_QUESTION for q in questions
    )
    if any(q.maximum_marks is None for q in questions):
        warnings.append(
            f"The paper showed no mark allocation for some questions; "
            f"{DEFAULT_MARKS_PER_QUESTION:g} marks each was assumed. Change "
            f"any mark below if that is wrong."
        )
    examination.maximum_marks = total_maximum
    examination.passing_marks = round(total_maximum * 0.4, 2)

    by_number = {a.question_number: a for a in answers if a.question_number}
    unpaired = [a for a in answers if not a.question_number]
    if unpaired:
        warnings.append(
            f"{len(unpaired)} answer(s) carried no question number and were "
            f"not marked."
        )

    for order, extracted in enumerate(questions):
        question = Question(
            college_id=job.college_id,
            examination_id=examination.id,
            question_number=extracted.number,
            display_order=order,
            question_type=QuestionType.SHORT_ANSWER.value,
            question_text=extracted.text,
            question_text_hindi=extracted.text,
            maximum_marks=extracted.maximum_marks or DEFAULT_MARKS_PER_QUESTION,
            is_teacher_verified=True,
        )
        db.add(question)
        db.flush()

        found = by_number.get(extracted.number)
        text = (found.text if found else "").strip()
        db.add(
            StudentAnswer(
                college_id=job.college_id,
                examination_id=examination.id,
                answer_sheet_id=job.answer_sheet_id,
                question_id=question.id,
                ocr_text=text or None,
                ocr_confidence=found.confidence if found else None,
                ocr_status="completed" if text else "blank",
                is_attempted=bool(text),
                is_illegible=bool(found and found.is_illegible),
            )
        )
    db.flush()

    payload["phase"] = "grade"
    payload["warnings"] = warnings
    # The bar now covers both halves of the work.
    job.total_units = (job.total_units or 0) + len(questions)
    log_event(
        logger, "quick_extract_materialised",
        examination=str(examination.id), questions=len(questions),
        answers=len(answers),
    )


def _step_grade(
    db: Session,
    job: AIJob,
    payload: Dict[str, Any],
    *,
    client: LLMProvider,
    settings: Settings,
) -> Dict[str, Any]:
    """Mark exactly one question."""
    pending = db.scalars(
        select(StudentAnswer)
        .join(Question, Question.id == StudentAnswer.question_id)
        .outerjoin(
            Evaluation,
            (Evaluation.student_answer_id == StudentAnswer.id)
            & (Evaluation.is_current.is_(True)),
        )
        .where(
            StudentAnswer.answer_sheet_id == job.answer_sheet_id,
            Evaluation.id.is_(None),
        )
        .order_by(Question.display_order)
    ).first()

    if pending is None:
        payload["phase"] = "done"
        sheet = db.get(AnswerSheet, job.answer_sheet_id)
        if sheet is not None:
            sheet.status = SheetStatus.EVALUATED.value
        return {"phase": "done", "label": "Finished"}

    question = db.get(Question, pending.question_id)
    warnings: List[str] = list(payload.get("warnings", []))
    answer_text = (pending.corrected_text or pending.ocr_text or "").strip()

    if not answer_text:
        _persist_evaluation(
            db, user_id=job.requested_by, examination_id=job.examination_id,
            question=question, student_answer=pending, awarded=0.0,
            status=EvaluationStatus.NEEDS_MANUAL_REVIEW,
            feedback="No answer was found for this question.",
            confidence=None,
            review_reasons=[
                "Nothing was found to mark - confirm the student did not "
                "answer this."
            ],
            model_id=client.model,
        )
    else:
        # The language the answer was written in, recorded at extraction.
        language = next(
            (
                a.get("language")
                for a in payload.get("answers", [])
                if a.get("question_number") == question.question_number
            ),
            None,
        )
        grade, error = _grade_one(
            client=client, question=question, answer_text=answer_text,
            confidence=pending.ocr_confidence, subject_hint=None,
            language=language,
            calibration=build_calibration_note(db, job.college_id),
        )
        if grade is None:
            warnings.append(
                f"Q{question.question_number} could not be marked: {error}"
            )
            _persist_evaluation(
                db, user_id=job.requested_by, examination_id=job.examination_id,
                question=question, student_answer=pending, awarded=0.0,
                status=EvaluationStatus.FAILED,
                feedback=f"Marking failed: {error}", confidence=None,
                review_reasons=[str(error)], model_id=client.model,
            )
        else:
            awarded, clamp_warnings = _clamp(grade, question)
            warnings.extend(clamp_warnings)
            _persist_evaluation(
                db, user_id=job.requested_by, examination_id=job.examination_id,
                question=question, student_answer=pending, awarded=awarded,
                status=(
                    EvaluationStatus.NEEDS_MANUAL_REVIEW
                    if grade.needs_teacher_review
                    else EvaluationStatus.COMPLETED
                ),
                feedback=grade.feedback_hindi or grade.feedback_english,
                feedback_english=grade.feedback_english,
                confidence=grade.confidence,
                review_reasons=(
                    [grade.review_reason] if grade.review_reason else []
                ),
                model_id=client.model, points=grade.points,
            )

    payload["warnings"] = warnings
    job.completed_units += 1
    return {
        "phase": "grade",
        "label": f"Marked question {question.question_number}",
    }


# ------------------------------------------------------------------ helpers

def _batch_count(pages: int) -> int:
    return -(-pages // PAGES_PER_CALL) if pages else 0


def _page_count(document: UploadedDocument) -> int:
    if document.content_type != "application/pdf":
        return 1
    import fitz

    with fitz.open(stream=document.data, filetype="pdf") as pdf:
        if pdf.page_count == 0:
            raise ValidationError(f"{document.filename} has no pages.")
        if pdf.page_count > MAX_PAGES:
            raise ValidationError(
                f"{document.filename} has {pdf.page_count} pages; this "
                f"handles up to {MAX_PAGES} in one go. Split it and "
                f"evaluate each part.",
                details={"page_count": pdf.page_count, "maximum": MAX_PAGES},
            )
        return pdf.page_count


def _render_range(
    storage_key: str, offset: int, count: int, settings: Settings
) -> List[bytes]:
    """Render just the pages this step needs, from the stored original.

    Re-reading the file each step is cheaper than storing a PNG per page,
    and the original is the thing that must survive anyway.
    """
    storage = get_storage(settings)
    data = storage.get(storage_key)
    if not data[:5].startswith(b"%PDF"):
        return [data]

    import fitz

    images: List[bytes] = []
    with fitz.open(stream=data, filetype="pdf") as pdf:
        zoom = settings.OCR_RENDER_DPI / 72.0
        for index in range(offset, min(offset + count, pdf.page_count)):
            pixmap = pdf[index].get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            images.append(pixmap.tobytes("png"))
    return images


def _extract_batch(
    *,
    client: LLMProvider,
    pages: Sequence[bytes],
    expect: str,
    first_page: int,
    total_pages: int,
    filename: str,
) -> ExtractionResponse:
    call = client.call_structured(
        system_prompt=QUICK_EXTRACT_SYSTEM_PROMPT,
        user_content=[
            text_block(
                build_extract_user_message(
                    page_count=len(pages), expect=expect, filename=filename,
                    first_page=first_page, total_pages=total_pages,
                )
            ),
            *_image_blocks(pages),
        ],
        response_model=ExtractionResponse,
        operation="quick_extract",
        prompt_version=QUICK_EXTRACT_PROMPT_VERSION,
        max_tokens=EXTRACT_MAX_TOKENS_PER_PAGE * max(len(pages), 1),
    )
    if not call.success or call.parsed is None:
        raise ValidationError(
            f"Could not read {filename} (pages {first_page}\u2013"
            f"{first_page + len(pages) - 1}): "
            f"{call.error_message or call.error_code}",
            details={"error_code": call.error_code},
        )
    return call.parsed


def _persist_evaluation(
    db: Session,
    *,
    user_id: Optional[uuid.UUID],
    examination_id: uuid.UUID,
    question: Question,
    student_answer: StudentAnswer,
    awarded: float,
    status: EvaluationStatus,
    feedback: str,
    confidence: Optional[float],
    review_reasons: Sequence[str],
    model_id: str,
    points: Optional[Sequence[Any]] = None,
    feedback_english: str = "",
) -> Evaluation:
    """Write the same Evaluation row the full workflow writes.

    So an amendment later supersedes rather than overwrites, and the history
    endpoint works without knowing simple mode exists.
    """
    evaluation = Evaluation(
        college_id=question.college_id,
        examination_id=examination_id,
        student_answer_id=student_answer.id,
        question_id=question.id,
        created_by=user_id,
        attempt=1,
        source=EvaluationSource.AI_PRIMARY.value,
        status=status.value,
        is_current=True,
        maximum_marks=question.maximum_marks,
        awarded_marks=awarded,
        model_id=model_id,
        prompt_version=QUICK_GRADE_PROMPT_VERSION,
        feedback_hindi=feedback,
        # Both are kept. Which one a teacher is shown depends on the language
        # the student wrote in - telling someone who answered in English why
        # they lost marks, in Hindi, is a worse answer than no feedback.
        feedback_english=feedback_english,
        evaluation_confidence=confidence,
        manual_review_required=status != EvaluationStatus.COMPLETED,
        review_reasons=list(review_reasons),
        ocr_confidence_at_evaluation=student_answer.ocr_confidence,
    )
    db.add(evaluation)
    db.flush()

    for index, point in enumerate(points or []):
        db.add(
            ScoreComponent(
                college_id=question.college_id,
                evaluation_id=evaluation.id,
                sequence=index,
                criterion=point.point[:255],
                maximum_marks=0.0,
                awarded_marks=0.0,
                evidence=point.evidence,
                feedback="credited" if point.credited else "not credited",
            )
        )
    db.flush()
    return evaluation
