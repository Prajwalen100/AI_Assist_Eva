"""Answer-sheet intake and processing (Phases 3B and 4).

Handles upload validation, duplicate detection, page ordering, rasterisation,
OCR and the mapping of recognised text onto the examination's questions.

Student answer records are created for *every* question on the paper, attempted
or not. A question with no writing against it is an explicit non-attempt rather
than a missing row, which keeps the totals honest and gives the review UI
something to show.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import (
    DuplicateSubmissionError, NotFoundError, UploadRejectedError, ValidationError,
    WorkflowStateError,
)
from app.core.logging import get_logger, log_event
from app.db.enums import ExamStatus, OCRStatus, SheetStatus
from app.db.models import (
    AnswerEvidence, AnswerPage, AnswerSheet, Examination, Question, Student,
    StudentAnswer, User,
)
from app.services.ocr import document as doc
from app.services.ocr.base import OCRStatusCode
from app.services.ocr.pipeline import PageProcessingResult, process_page
from app.services.ocr.segmentation import SegmentedAnswer, segment_answers
from app.services.storage import StorageProvider, build_key, compute_checksum, get_storage

logger = get_logger(__name__)


# --------------------------------------------------------------------- upload

def create_answer_sheet(
    db: Session,
    *,
    examination: Examination,
    student: Student,
    uploaded_by: User,
    file_bytes: bytes,
    filename: str,
    declared_content_type: str,
    batch_id: Optional[uuid.UUID] = None,
    allow_resubmission: bool = False,
    settings: Optional[Settings] = None,
    storage: Optional[StorageProvider] = None,
) -> AnswerSheet:
    """Validate and store one submission."""
    settings = settings or get_settings()
    storage = storage or get_storage(settings)

    if examination.status not in (
        ExamStatus.APPROVED.value, ExamStatus.EVALUATING.value,
        ExamStatus.REVIEW.value,
    ):
        raise WorkflowStateError(
            f"Examination '{examination.title}' is {examination.status}; answer "
            f"sheets can only be uploaded once it has been approved.",
            details={"status": examination.status},
        )
    if student.college_id != examination.college_id:
        raise ValidationError("Student does not belong to this examination's college")

    content_type = doc.validate_upload(
        file_bytes,
        declared_content_type=declared_content_type,
        filename=filename,
        max_bytes=settings.max_upload_bytes,
        allowed_types=settings.allowed_upload_types,
    )
    checksum = compute_checksum(file_bytes)

    # Duplicate detection, on two axes: the same student submitting twice, and
    # the same bytes arriving under a different name (a common bulk-upload
    # mistake that would otherwise create two sheets for one script).
    existing = db.scalars(
        select(AnswerSheet).where(
            AnswerSheet.examination_id == examination.id,
            AnswerSheet.student_id == student.id,
        )
    ).all()
    if existing and not allow_resubmission:
        raise DuplicateSubmissionError(
            f"An answer sheet for roll number {student.roll_number} has already "
            f"been submitted for this examination.",
            details={
                "existing_answer_sheet_id": str(existing[0].id),
                "existing_status": existing[0].status,
                "hint": "Pass allow_resubmission=true to record another attempt.",
            },
        )
    duplicate_bytes = db.scalars(
        select(AnswerSheet).where(
            AnswerSheet.examination_id == examination.id,
            AnswerSheet.checksum_sha256 == checksum,
        )
    ).first()
    if duplicate_bytes is not None:
        raise DuplicateSubmissionError(
            "This exact file has already been uploaded for this examination"
            + (
                f" (roll number {db.get(Student, duplicate_bytes.student_id).roll_number})"
                if db.get(Student, duplicate_bytes.student_id) else ""
            ),
            details={
                "existing_answer_sheet_id": str(duplicate_bytes.id),
                "checksum_sha256": checksum,
            },
        )

    if content_type == doc.PDF_TYPE:
        page_count = doc.count_pdf_pages(file_bytes)
        if page_count > settings.MAX_PAGES_PER_SHEET:
            raise UploadRejectedError(
                f"{filename}: {page_count} pages exceeds the "
                f"{settings.MAX_PAGES_PER_SHEET}-page limit",
                details={"page_count": page_count},
            )
    else:
        page_count = 1

    key = build_key(
        college_id=examination.college_id,
        category="answer-sheets",
        filename=filename,
        examination_id=examination.id,
    )
    storage.put(key, file_bytes, content_type)

    sheet = AnswerSheet(
        college_id=examination.college_id,
        examination_id=examination.id,
        student_id=student.id,
        uploaded_by=uploaded_by.id,
        attempt_number=len(existing) + 1,
        status=SheetStatus.UPLOADED.value,
        original_file_name=filename,
        storage_key=key,
        content_type=content_type,
        size_bytes=len(file_bytes),
        checksum_sha256=checksum,
        page_count=page_count,
        batch_id=batch_id,
        progress={"stage": "uploaded", "pages": page_count},
    )
    db.add(sheet)
    db.flush()

    log_event(
        logger, "answer_sheet_uploaded",
        sheet=str(sheet.id), exam=str(examination.id), roll=student.roll_number,
        pages=page_count, bytes=len(file_bytes), content_type=content_type,
    )
    return sheet


def append_image_pages(
    db: Session,
    *,
    answer_sheet: AnswerSheet,
    files: Sequence[Tuple[str, str, bytes]],
    settings: Optional[Settings] = None,
    storage: Optional[StorageProvider] = None,
) -> AnswerSheet:
    """Add further page images to an existing sheet, preserving order.

    Used when a student photographs pages individually. Order is the order the
    files are supplied; the caller is responsible for sorting them, and the
    upload UI makes that explicit and re-orderable.
    """
    settings = settings or get_settings()
    storage = storage or get_storage(settings)
    if answer_sheet.status not in (SheetStatus.UPLOADED.value, SheetStatus.QUEUED.value):
        raise WorkflowStateError(
            "Pages can only be added before processing starts",
            details={"status": answer_sheet.status},
        )

    next_page = answer_sheet.page_count
    for filename, declared_type, data in files:
        content_type = doc.validate_upload(
            data,
            declared_content_type=declared_type,
            filename=filename,
            max_bytes=settings.max_upload_bytes,
            allowed_types=settings.allowed_upload_types,
        )
        if content_type == doc.PDF_TYPE:
            raise ValidationError(
                f"{filename}: only images can be appended to an existing sheet"
            )
        next_page += 1
        if next_page > settings.MAX_PAGES_PER_SHEET:
            raise UploadRejectedError(
                f"Adding {filename} would exceed the "
                f"{settings.MAX_PAGES_PER_SHEET}-page limit"
            )
        key = build_key(
            college_id=answer_sheet.college_id,
            category="answer-sheets",
            filename=filename,
            answer_sheet_id=answer_sheet.id,
            page_number=next_page,
            variant="original",
        )
        storage.put(key, data, content_type)
        db.add(
            AnswerPage(
                college_id=answer_sheet.college_id,
                answer_sheet_id=answer_sheet.id,
                page_number=next_page,
                storage_key=key,
                ocr_status=OCRStatus.PENDING.value,
            )
        )

    answer_sheet.page_count = next_page
    db.flush()
    return answer_sheet


# ----------------------------------------------------------------- processing

def materialise_pages(
    db: Session,
    answer_sheet: AnswerSheet,
    *,
    settings: Optional[Settings] = None,
    storage: Optional[StorageProvider] = None,
) -> List[AnswerPage]:
    """Rasterise the upload into ``answer_pages`` rows (Phase 12 job 1).

    Idempotent: re-running on a sheet that already has pages returns them
    rather than duplicating, so a retried job is safe.
    """
    settings = settings or get_settings()
    storage = storage or get_storage(settings)

    existing = db.scalars(
        select(AnswerPage)
        .where(AnswerPage.answer_sheet_id == answer_sheet.id)
        .order_by(AnswerPage.page_number)
    ).all()
    if existing:
        return list(existing)

    source = storage.get(answer_sheet.storage_key)
    rendered = doc.to_pages(
        source,
        content_type=answer_sheet.content_type,
        dpi=settings.OCR_RENDER_DPI,
        max_pages=settings.MAX_PAGES_PER_SHEET,
    )

    pages: List[AnswerPage] = []
    for page in rendered:
        key = build_key(
            college_id=answer_sheet.college_id,
            category="answer-sheets",
            filename=f"page-{page.page_number:04d}.png",
            answer_sheet_id=answer_sheet.id,
            page_number=page.page_number,
            variant="original",
        )
        storage.put(key, page.image_bytes, "image/png")
        row = AnswerPage(
            college_id=answer_sheet.college_id,
            answer_sheet_id=answer_sheet.id,
            page_number=page.page_number,
            storage_key=key,
            width=page.width,
            height=page.height,
            ocr_status=OCRStatus.PENDING.value,
            ocr_metadata={"embedded_text_present": bool(page.embedded_text)},
        )
        db.add(row)
        pages.append(row)

    answer_sheet.page_count = len(pages)
    answer_sheet.status = SheetStatus.PREPROCESSING.value
    answer_sheet.progress = {
        **(answer_sheet.progress or {}),
        "stage": "pages_rendered",
        "pages": len(pages),
    }
    db.flush()
    log_event(
        logger, "answer_sheet_pages_rendered",
        sheet=str(answer_sheet.id), pages=len(pages),
    )
    return pages


def run_ocr_for_page(
    db: Session,
    page: AnswerPage,
    *,
    expected_question_numbers: Optional[Sequence[str]] = None,
    settings: Optional[Settings] = None,
    storage: Optional[StorageProvider] = None,
) -> PageProcessingResult:
    """OCR one page and persist the outcome onto ``answer_pages``.

    The raw OCR output is written once and never edited afterwards; teacher
    corrections live on ``student_answers.corrected_text``.
    """
    settings = settings or get_settings()
    storage = storage or get_storage(settings)

    page.ocr_status = OCRStatus.RUNNING.value
    db.flush()

    image_bytes = storage.get(page.storage_key)
    embedded = None
    if (page.ocr_metadata or {}).get("embedded_text_present"):
        sheet = db.get(AnswerSheet, page.answer_sheet_id)
        if sheet and sheet.content_type == doc.PDF_TYPE:
            try:
                rendered = doc.render_pdf_pages(
                    storage.get(sheet.storage_key),
                    dpi=settings.OCR_RENDER_DPI,
                    first_page=page.page_number,
                    last_page=page.page_number,
                    max_pages=settings.MAX_PAGES_PER_SHEET,
                )
                embedded = rendered[0].embedded_text if rendered else None
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "embedded_text_reload_failed page=%s error=%s",
                    page.id, type(exc).__name__,
                )

    result = process_page(
        image_bytes=image_bytes,
        college_id=page.college_id,
        answer_sheet_id=page.answer_sheet_id,
        page_number=page.page_number,
        expected_question_numbers=expected_question_numbers,
        storage=storage,
        settings=settings,
        embedded_text=embedded,
    )

    ocr = result.ocr_result
    page.preprocessed_storage_key = result.preprocessed_key
    page.rotation_applied = result.rotation_applied
    page.preprocessing_metadata = {
        **result.preprocessing_metadata, **result.layout,
    }
    page.width = result.width or page.width
    page.height = result.height or page.height
    page.ocr_provider = ocr.provider
    page.ocr_model = ocr.model
    page.ocr_raw_text = ocr.text or None
    page.ocr_confidence = ocr.confidence
    page.ocr_regions = [r.to_dict() for r in ocr.regions]
    page.ocr_metadata = {**(page.ocr_metadata or {}), **ocr.metadata}
    page.ocr_error = ocr.error_message
    page.ocr_status = _map_ocr_status(ocr.status).value
    db.flush()
    return result


def _map_ocr_status(code: OCRStatusCode) -> OCRStatus:
    return {
        OCRStatusCode.OK: OCRStatus.COMPLETED,
        OCRStatusCode.LOW_CONFIDENCE: OCRStatus.LOW_CONFIDENCE,
        OCRStatusCode.ILLEGIBLE: OCRStatus.ILLEGIBLE,
        OCRStatusCode.NOT_CONFIGURED: OCRStatus.NOT_CONFIGURED,
        OCRStatusCode.PROVIDER_ERROR: OCRStatus.FAILED,
        OCRStatusCode.UNSUPPORTED_INPUT: OCRStatus.FAILED,
    }.get(code, OCRStatus.FAILED)


def segment_sheet(
    db: Session, answer_sheet: AnswerSheet
) -> List[StudentAnswer]:
    """Map recognised text onto questions, creating ``student_answers``.

    A row is created for every question on the paper. Where nothing was
    recognised the row records a non-attempt with the reason, so a reviewer can
    tell "the student left it blank" apart from "OCR could not read it".
    """
    from app.services.ocr.base import OCRRegion, RegionKind  # local: avoid cycle

    questions: Sequence[Question] = db.scalars(
        select(Question)
        .where(
            Question.examination_id == answer_sheet.examination_id,
            Question.parent_question_id.is_(None),
        )
        .order_by(Question.display_order)
    ).all()
    if not questions:
        raise WorkflowStateError(
            "This examination has no questions configured, so answers cannot be "
            "mapped. Configure and approve the question list first."
        )

    pages = db.scalars(
        select(AnswerPage)
        .where(AnswerPage.answer_sheet_id == answer_sheet.id)
        .order_by(AnswerPage.page_number)
    ).all()

    expected = [q.question_number for q in questions]
    merged: Dict[str, SegmentedAnswer] = {}
    unmapped: List[str] = []
    ocr_unavailable = False
    page_confidences: List[float] = []

    for page in pages:
        if page.ocr_status == OCRStatus.NOT_CONFIGURED.value:
            ocr_unavailable = True
            continue
        regions = [
            OCRRegion(
                region_id=str(r.get("id") or f"p{page.page_number}-{i}"),
                text=str(r.get("text") or ""),
                confidence=float(r.get("confidence") or 0.0),
                bbox=None,
                kind=_region_kind(r.get("kind"), RegionKind),
                detected_question_number=r.get("detected_question_number"),
                is_illegible=bool(r.get("is_illegible")),
                metadata={"bbox": r.get("bbox")},
            )
            for i, r in enumerate(page.ocr_regions or [])
        ]
        if page.ocr_confidence is not None:
            page_confidences.append(page.ocr_confidence)

        result = segment_answers(
            regions, expected_question_numbers=expected, page_number=page.page_number
        )
        for answer in result.answers:
            # Attach the page each piece of evidence came from.
            for ev in answer.evidence:
                ev["page_id"] = str(page.id)
                ev["page_number"] = page.page_number
            existing = merged.get(answer.question_number)
            if existing is None:
                merged[answer.question_number] = answer
            else:
                existing.text = (existing.text + "\n" + answer.text).strip()
                existing.evidence.extend(answer.evidence)
                existing.confidence = min(existing.confidence, answer.confidence)
                existing.notes.extend(answer.notes)
        if result.unmapped_text.strip():
            unmapped.append(f"[page {page.page_number}] {result.unmapped_text}")

    by_number = {q.question_number: q for q in questions}
    existing_answers = {
        a.question_id: a
        for a in db.scalars(
            select(StudentAnswer).where(
                StudentAnswer.answer_sheet_id == answer_sheet.id
            )
        ).all()
    }

    created: List[StudentAnswer] = []
    for question in questions:
        segment = merged.get(question.question_number)
        answer = existing_answers.get(question.id)
        if answer is None:
            answer = StudentAnswer(
                college_id=answer_sheet.college_id,
                examination_id=answer_sheet.examination_id,
                answer_sheet_id=answer_sheet.id,
                question_id=question.id,
            )
            db.add(answer)
            db.flush()
        created.append(answer)

        if segment is None:
            answer.ocr_text = None
            answer.ocr_confidence = None
            answer.is_attempted = False
            answer.word_count = 0
            answer.mapping_confidence = 0.0
            if ocr_unavailable:
                answer.ocr_status = OCRStatus.NOT_CONFIGURED.value
                answer.is_attempted = True  # unknown, not a confirmed non-attempt
                answer.correction_note = (
                    "OCR is not configured; this answer needs manual transcription "
                    "before it can be evaluated."
                )
            else:
                answer.ocr_status = OCRStatus.COMPLETED.value
                answer.correction_note = (
                    "No writing was recognised against this question number. "
                    "Confirm whether the student attempted it."
                )
            continue

        answer.ocr_text = segment.text or None
        answer.ocr_confidence = round(segment.confidence, 4)
        answer.is_attempted = bool(segment.text.strip())
        answer.is_illegible = segment.is_illegible
        answer.word_count = segment.word_count
        answer.mapping_confidence = round(segment.confidence, 4)
        answer.mapping_confirmed = False
        answer.ocr_status = (
            OCRStatus.ILLEGIBLE.value if segment.is_illegible
            else OCRStatus.LOW_CONFIDENCE.value
            if segment.confidence < get_settings().OCR_MIN_CONFIDENCE
            else OCRStatus.COMPLETED.value
        )
        if segment.notes:
            answer.correction_note = " ".join(segment.notes)

        # Replace evidence rows so a re-run does not duplicate them.
        for stale in list(answer.evidence or []):
            db.delete(stale)
        for index, ev in enumerate(segment.evidence):
            bbox = ev.get("bbox") or {}
            page_id = ev.get("page_id")
            if not page_id:
                continue
            db.add(
                AnswerEvidence(
                    college_id=answer_sheet.college_id,
                    student_answer_id=answer.id,
                    answer_page_id=uuid.UUID(page_id),
                    sequence=index,
                    region_id=ev.get("region_id"),
                    text_snippet=ev.get("text_snippet"),
                    bbox_x=bbox.get("x"),
                    bbox_y=bbox.get("y"),
                    bbox_width=bbox.get("width"),
                    bbox_height=bbox.get("height"),
                    confidence=ev.get("confidence"),
                )
            )

    unexpected = sorted(set(merged) - set(by_number))
    progress = dict(answer_sheet.progress or {})
    progress.update(
        {
            "stage": "segmented",
            "answers_created": len(created),
            "questions_matched": len([q for q in questions if q.question_number in merged]),
            "unexpected_question_numbers": unexpected,
            "unmapped_text_present": bool(unmapped),
            "ocr_unavailable": ocr_unavailable,
            "mean_page_confidence": (
                round(sum(page_confidences) / len(page_confidences), 4)
                if page_confidences else None
            ),
        }
    )
    answer_sheet.progress = progress
    answer_sheet.status = (
        SheetStatus.OCR_REVIEW.value
        if (ocr_unavailable or unmapped or unexpected)
        else SheetStatus.SEGMENTED.value
    )
    db.flush()

    log_event(
        logger, "answer_sheet_segmented",
        sheet=str(answer_sheet.id), answers=len(created),
        matched=progress["questions_matched"], unexpected=len(unexpected),
        ocr_unavailable=ocr_unavailable,
    )
    return created


def _region_kind(raw: Any, region_kind_cls):
    try:
        return region_kind_cls(raw)
    except (ValueError, TypeError):
        return region_kind_cls.ANSWER_TEXT
