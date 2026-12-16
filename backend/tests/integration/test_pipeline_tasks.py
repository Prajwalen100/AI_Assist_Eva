"""The background pipeline, run end to end in Celery eager mode."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.db.enums import JobStatus, SheetStatus
from app.db.models import AIJob, AnswerPage, AnswerSheet, StudentAnswer
from app.services.exam.answer_sheet_service import create_answer_sheet
from app.workers.jobs import enqueue_job, finish_job, make_idempotency_key, start_job
from app.workers.tasks.pipeline import process_answer_sheet_task
from tests.fixtures.sheet_factory import render_pdf


def test_full_pipeline_without_ocr_or_ai_configured(db, exam_setup):
    """A fresh deployment must complete the pipeline and report honestly."""
    sheet = create_answer_sheet(
        db,
        examination=exam_setup["examination"],
        student=exam_setup["student"],
        uploaded_by=exam_setup["teacher"],
        file_bytes=render_pdf(pages=2),
        filename="script.pdf",
        declared_content_type="application/pdf",
    )
    sheet_id = str(sheet.id)
    db.commit()

    result = process_answer_sheet_task.run(sheet_id, evaluate=True)

    assert result["pages"] == 2
    # OCR is unconfigured, so nothing was evaluated - and crucially nothing was
    # graded zero either.
    assert result["evaluated"] == 0
    assert result["skipped"] >= 1

    db.expire_all()
    pages = db.scalars(
        select(AnswerPage).where(AnswerPage.answer_sheet_id == sheet.id)
    ).all()
    assert len(pages) == 2
    assert all(p.ocr_status == "not_configured" for p in pages)
    assert all(p.preprocessed_storage_key for p in pages)

    answers = db.scalars(
        select(StudentAnswer).where(StudentAnswer.answer_sheet_id == sheet.id)
    ).all()
    assert len(answers) == 2

    refreshed = db.get(AnswerSheet, sheet.id)
    assert refreshed.total_awarded_marks in (0.0, None)
    assert refreshed.progress["ocr_unavailable"] is True

    parent = db.scalars(
        select(AIJob).where(
            AIJob.idempotency_key == make_idempotency_key(
                __import__("app.db.enums", fromlist=["JobType"]).JobType.PDF_CONVERSION,
                sheet.id, "pipeline",
            )
        )
    ).first()
    assert parent is not None
    assert parent.status == JobStatus.SUCCEEDED.value
    assert parent.progress_percent == 100


def test_job_enqueue_is_idempotent(db, exam_setup):
    from app.db.enums import JobType

    target = uuid.uuid4()
    first = enqueue_job(
        db, job_type=JobType.OCR, target_type="answer_page", target_id=target,
        college_id=exam_setup["college"].id,
    )
    second = enqueue_job(
        db, job_type=JobType.OCR, target_type="answer_page", target_id=target,
        college_id=exam_setup["college"].id,
    )
    assert first.id == second.id
    assert db.scalars(select(AIJob)).all().__len__() == 1


def test_failed_job_can_be_requeued_under_the_same_key(db, exam_setup):
    from app.db.enums import JobType

    target = uuid.uuid4()
    job = enqueue_job(
        db, job_type=JobType.EVALUATION, target_type="student_answer",
        target_id=target, college_id=exam_setup["college"].id,
    )
    start_job(db, job)
    finish_job(
        db, job, status=JobStatus.FAILED, error_code="RateLimitError",
        error_message="429",
    )
    assert job.status == JobStatus.FAILED.value

    requeued = enqueue_job(
        db, job_type=JobType.EVALUATION, target_type="student_answer",
        target_id=target, college_id=exam_setup["college"].id,
    )
    assert requeued.id == job.id
    assert requeued.status == JobStatus.QUEUED.value
    assert requeued.error_code is None


def test_evaluation_task_skips_an_already_evaluated_answer(db, exam_setup):
    """Cost control: a re-run must not pay for the same answer twice."""
    from app.services.ai.evaluator import evaluate_answer
    from app.workers.tasks.pipeline import evaluate_answer_task
    from tests.fixtures.fake_ai import FakeAIProvider, evaluation_payload

    sheet = AnswerSheet(
        college_id=exam_setup["college"].id,
        examination_id=exam_setup["examination"].id,
        student_id=exam_setup["student"].id,
        uploaded_by=exam_setup["teacher"].id,
        status=SheetStatus.SEGMENTED.value,
        original_file_name="s.pdf", storage_key="k",
        content_type="application/pdf", size_bytes=1,
        checksum_sha256="b" * 64, page_count=1,
    )
    db.add(sheet)
    db.flush()
    question = exam_setup["questions"][0]
    answer = StudentAnswer(
        college_id=exam_setup["college"].id,
        examination_id=exam_setup["examination"].id,
        answer_sheet_id=sheet.id,
        question_id=question.id,
        ocr_text="समाजीकरण एक प्रक्रिया है।",
        ocr_confidence=0.9,
        ocr_status="completed",
    )
    db.add(answer)
    db.flush()
    evaluate_answer(
        db, answer,
        client=FakeAIProvider(
            {"evaluation": evaluation_payload(question.id, awarded=7.0)}
        ),
        run_quality_check=False,
    )
    db.commit()

    outcome = evaluate_answer_task.run(str(answer.id))
    assert outcome["skipped"] is True
    assert "already exists" in outcome["reason"]
