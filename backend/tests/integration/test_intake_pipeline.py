"""End-to-end intake: upload -> rasterise -> OCR -> segment.

Runs with OCR deliberately unconfigured, which is the state of a fresh
deployment. The point of the test is that the pipeline completes and reports
NOT_CONFIGURED honestly rather than producing empty answers that would grade as
zero.
"""
from __future__ import annotations

import pytest

from app.core.errors import DuplicateSubmissionError, WorkflowStateError
from app.db.enums import ExamStatus, OCRStatus, SheetStatus
from app.services.exam.answer_sheet_service import (
    create_answer_sheet, materialise_pages, run_ocr_for_page, segment_sheet,
)
from tests.fixtures.sheet_factory import render_answer_page, render_pdf


def test_pdf_upload_through_segmentation(db, exam_setup):
    exam = exam_setup["examination"]
    pdf = render_pdf(pages=2)

    sheet = create_answer_sheet(
        db,
        examination=exam,
        student=exam_setup["student"],
        uploaded_by=exam_setup["teacher"],
        file_bytes=pdf,
        filename="answer-script.pdf",
        declared_content_type="application/pdf",
    )
    assert sheet.status == SheetStatus.UPLOADED.value
    assert sheet.page_count == 2
    assert len(sheet.checksum_sha256) == 64

    pages = materialise_pages(db, sheet)
    assert len(pages) == 2
    assert [p.page_number for p in pages] == [1, 2]
    # The original upload key is untouched and distinct from every page key.
    assert all(p.storage_key != sheet.storage_key for p in pages)

    for page in pages:
        run_ocr_for_page(db, page, expected_question_numbers=["1", "2"])
        assert page.ocr_status == OCRStatus.NOT_CONFIGURED.value
        # The derivative was written to its own key: the scan is preserved.
        assert page.preprocessed_storage_key
        assert page.preprocessed_storage_key != page.storage_key
        assert page.ocr_error and "not configured" in page.ocr_error.lower()
        assert not page.ocr_raw_text

    answers = segment_sheet(db, sheet)
    # One row per question on the paper, attempted or not.
    assert len(answers) == len(exam_setup["questions"])
    assert sheet.status == SheetStatus.OCR_REVIEW.value
    assert sheet.progress["ocr_unavailable"] is True
    for answer in answers:
        assert answer.ocr_status == OCRStatus.NOT_CONFIGURED.value
        assert answer.ocr_text is None
        assert "manual transcription" in (answer.correction_note or "")


def test_single_image_upload(db, exam_setup):
    sheet = create_answer_sheet(
        db,
        examination=exam_setup["examination"],
        student=exam_setup["student"],
        uploaded_by=exam_setup["teacher"],
        file_bytes=render_answer_page(skew_degrees=-3.5),
        filename="page1.png",
        declared_content_type="image/png",
    )
    pages = materialise_pages(db, sheet)
    assert len(pages) == 1
    result = run_ocr_for_page(db, pages[0])
    # Deskew ran on the real image and recovered the rotation.
    assert pages[0].rotation_applied == pytest.approx(3.5, abs=0.6)
    assert pages[0].preprocessing_metadata["body_region_count"] > 0


def test_duplicate_submission_rejected(db, exam_setup):
    kwargs = dict(
        examination=exam_setup["examination"],
        student=exam_setup["student"],
        uploaded_by=exam_setup["teacher"],
        file_bytes=render_pdf(pages=1),
        filename="script.pdf",
        declared_content_type="application/pdf",
    )
    create_answer_sheet(db, **kwargs)
    db.commit()
    with pytest.raises(DuplicateSubmissionError) as exc:
        create_answer_sheet(db, **kwargs)
    assert "already been submitted" in exc.value.message
    assert exc.value.code == "DUPLICATE_SUBMISSION"


def test_identical_bytes_under_different_name_rejected(db, exam_setup):
    from tests.conftest import make_student

    pdf = render_pdf(pages=1)
    create_answer_sheet(
        db,
        examination=exam_setup["examination"],
        student=exam_setup["student"],
        uploaded_by=exam_setup["teacher"],
        file_bytes=pdf,
        filename="a.pdf",
        declared_content_type="application/pdf",
    )
    other = make_student(
        db, exam_setup["college"], exam_setup["department"], roll="SOC2026099"
    )
    db.commit()
    with pytest.raises(DuplicateSubmissionError) as exc:
        create_answer_sheet(
            db,
            examination=exam_setup["examination"],
            student=other,
            uploaded_by=exam_setup["teacher"],
            file_bytes=pdf,
            filename="completely-different-name.pdf",
            declared_content_type="application/pdf",
        )
    assert "exact file" in exc.value.message


def test_upload_blocked_before_exam_approval(db, exam_setup):
    exam = exam_setup["examination"]
    exam.status = ExamStatus.DRAFT.value
    db.flush()
    with pytest.raises(WorkflowStateError) as exc:
        create_answer_sheet(
            db,
            examination=exam,
            student=exam_setup["student"],
            uploaded_by=exam_setup["teacher"],
            file_bytes=render_pdf(pages=1),
            filename="x.pdf",
            declared_content_type="application/pdf",
        )
    assert "approved" in exc.value.message


def test_materialise_pages_is_idempotent(db, exam_setup):
    sheet = create_answer_sheet(
        db,
        examination=exam_setup["examination"],
        student=exam_setup["student"],
        uploaded_by=exam_setup["teacher"],
        file_bytes=render_pdf(pages=3),
        filename="s.pdf",
        declared_content_type="application/pdf",
    )
    first = materialise_pages(db, sheet)
    second = materialise_pages(db, sheet)
    assert [p.id for p in first] == [p.id for p in second]
