"""Teacher authority, override history and the publication gate."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.core.errors import (
    ConflictError, PermissionDeniedError, ValidationError, WorkflowStateError,
)
from app.db.enums import (
    EvaluationSource, EvaluationStatus, ExamStatus, SheetStatus, UserRole,
)
from app.db.models import (
    AnswerSheet, AuditLog, Evaluation, EvaluationReview, ResultPublication,
    ReviewAction, ScoreComponent, StudentAnswer,
)
from app.services.exam.review_service import (
    approve_answer_sheet, override_marks, publish_results,
    results_are_visible_to_student, revoke_publication,
)
from app.services.exam.scoring import compute_sheet_totals
from tests.conftest import make_student, make_user
from tests.fixtures.fake_ai import FakeAIProvider, evaluation_payload


def _evaluated_sheet(db, exam_setup, *, marks=(8.0, 7.0)):
    """A sheet with one current AI evaluation per question."""
    from app.services.ai.evaluator import evaluate_answer

    sheet = AnswerSheet(
        college_id=exam_setup["college"].id,
        examination_id=exam_setup["examination"].id,
        student_id=exam_setup["student"].id,
        uploaded_by=exam_setup["teacher"].id,
        status=SheetStatus.EVALUATING.value,
        original_file_name="s.pdf", storage_key="k", content_type="application/pdf",
        size_bytes=1, checksum_sha256=uuid.uuid4().hex * 2, page_count=1,
    )
    db.add(sheet)
    db.flush()

    for index, question in enumerate(exam_setup["questions"]):
        answer = StudentAnswer(
            college_id=exam_setup["college"].id,
            examination_id=exam_setup["examination"].id,
            answer_sheet_id=sheet.id,
            question_id=question.id,
            ocr_text="समाजीकरण वह प्रक्रिया है जिसके द्वारा व्यक्ति सीखता है।",
            ocr_confidence=0.86,
            ocr_status="completed",
        )
        db.add(answer)
        db.flush()
        client = FakeAIProvider(
            {"evaluation": evaluation_payload(question.id, awarded=marks[index])}
        )
        evaluate_answer(db, answer, client=client, run_quality_check=False)
    db.flush()
    return sheet


def test_override_creates_new_row_and_preserves_ai_figure(db, exam_setup):
    sheet = _evaluated_sheet(db, exam_setup)
    evaluation = db.scalars(
        select(Evaluation).where(Evaluation.is_current.is_(True)).limit(1)
    ).first()
    ai_marks = evaluation.awarded_marks

    override = override_marks(
        db,
        evaluation=evaluation,
        reviewer=exam_setup["teacher"],
        awarded_marks=9.5,
        comment="Student's example is valid; restoring a mark.",
    )

    assert override.source == EvaluationSource.TEACHER_OVERRIDE.value
    assert override.awarded_marks == 9.5
    assert override.is_current is True
    assert override.supersedes_id == evaluation.id
    assert override.evaluation_confidence == 1.0

    db.refresh(evaluation)
    assert evaluation.is_current is False
    assert evaluation.awarded_marks == ai_marks, "AI figure must stay on record"
    assert evaluation.raw_response  # original response retained

    review = db.scalars(
        select(EvaluationReview).where(EvaluationReview.evaluation_id == override.id)
    ).first()
    assert review and review.original_marks == ai_marks and review.final_marks == 9.5

    actions = db.scalars(select(ReviewAction)).all()
    assert any(a.action_type == "marks_changed" for a in actions)
    assert any(
        a.action == "evaluation.marks_overridden" for a in db.scalars(select(AuditLog)).all()
    )


def test_override_cannot_exceed_question_maximum(db, exam_setup):
    sheet = _evaluated_sheet(db, exam_setup)
    evaluation = db.scalars(
        select(Evaluation).where(Evaluation.is_current.is_(True)).limit(1)
    ).first()
    with pytest.raises(ValidationError) as exc:
        override_marks(
            db, evaluation=evaluation, reviewer=exam_setup["teacher"], awarded_marks=11.0
        )
    assert "exceeds the question maximum" in exc.value.message


def test_override_rejects_negative_marks(db, exam_setup):
    _evaluated_sheet(db, exam_setup)
    evaluation = db.scalars(
        select(Evaluation).where(Evaluation.is_current.is_(True)).limit(1)
    ).first()
    with pytest.raises(ValidationError):
        override_marks(
            db, evaluation=evaluation, reviewer=exam_setup["teacher"], awarded_marks=-1.0
        )


def test_criterion_level_override_drives_the_total(db, exam_setup):
    _evaluated_sheet(db, exam_setup)
    evaluation = db.scalars(
        select(Evaluation).where(Evaluation.is_current.is_(True)).limit(1)
    ).first()
    override = override_marks(
        db,
        evaluation=evaluation,
        reviewer=exam_setup["teacher"],
        criterion_marks={"परिभाषा": 5.0, "उदाहरण": 2.0},
        comment="Definition is complete; example is thin.",
    )
    assert override.awarded_marks == pytest.approx(7.0)
    components = db.scalars(
        select(ScoreComponent).where(ScoreComponent.evaluation_id == override.id)
    ).all()
    assert sum(c.awarded_marks for c in components) == pytest.approx(7.0)
    assert all(c.teacher_awarded_marks is not None for c in components)


def test_criterion_override_rejects_unknown_criterion(db, exam_setup):
    _evaluated_sheet(db, exam_setup)
    evaluation = db.scalars(
        select(Evaluation).where(Evaluation.is_current.is_(True)).limit(1)
    ).first()
    with pytest.raises(ValidationError) as exc:
        override_marks(
            db, evaluation=evaluation, reviewer=exam_setup["teacher"],
            criterion_marks={"Nonexistent criterion": 3.0},
        )
    assert "Unknown criteria" in exc.value.message


def test_sheet_approval_requires_every_question_evaluated(db, exam_setup):
    sheet = AnswerSheet(
        college_id=exam_setup["college"].id,
        examination_id=exam_setup["examination"].id,
        student_id=exam_setup["student"].id,
        uploaded_by=exam_setup["teacher"].id,
        status=SheetStatus.EVALUATING.value,
        original_file_name="s.pdf", storage_key="k", content_type="application/pdf",
        size_bytes=1, checksum_sha256="a" * 64, page_count=1,
    )
    db.add(sheet)
    db.flush()
    with pytest.raises(WorkflowStateError) as exc:
        approve_answer_sheet(db, answer_sheet=sheet, reviewer=exam_setup["teacher"])
    assert "not been evaluated" in exc.value.message


def test_sheet_approval_blocked_while_flagged_for_review(db, exam_setup):
    sheet = _evaluated_sheet(db, exam_setup)
    evaluation = db.scalars(
        select(Evaluation).where(Evaluation.is_current.is_(True)).limit(1)
    ).first()
    evaluation.manual_review_required = True
    db.flush()
    with pytest.raises(WorkflowStateError) as exc:
        approve_answer_sheet(db, answer_sheet=sheet, reviewer=exam_setup["teacher"])
    assert "flagged for manual review" in exc.value.message


def test_sheet_approval_records_human_approver(db, exam_setup):
    sheet = _evaluated_sheet(db, exam_setup)
    approve_answer_sheet(
        db, answer_sheet=sheet, reviewer=exam_setup["teacher"], remarks="Well argued."
    )
    assert sheet.status == SheetStatus.APPROVED.value
    assert sheet.approved_by == exam_setup["teacher"].id
    assert sheet.approved_at is not None
    assert sheet.total_awarded_marks == pytest.approx(15.0)


def test_publication_requires_authorisation(db, exam_setup):
    sheet = _evaluated_sheet(db, exam_setup)
    approve_answer_sheet(db, answer_sheet=sheet, reviewer=exam_setup["teacher"])
    unauthorised = make_user(
        db, exam_setup["college"], role=UserRole.TEACHER, can_publish=False
    )
    with pytest.raises(PermissionDeniedError) as exc:
        publish_results(
            db, examination=exam_setup["examination"], publisher=unauthorised
        )
    assert "not authorised to publish" in exc.value.message


def test_publication_blocked_until_every_sheet_approved(db, exam_setup):
    _evaluated_sheet(db, exam_setup)  # evaluated but not approved
    with pytest.raises(WorkflowStateError) as exc:
        publish_results(
            db, examination=exam_setup["examination"], publisher=exam_setup["teacher"]
        )
    assert "not been approved by a teacher" in exc.value.message
    assert exc.value.details["unapproved_count"] == 1


def test_results_hidden_from_students_until_published(db, exam_setup):
    sheet = _evaluated_sheet(db, exam_setup)
    exam = exam_setup["examination"]
    assert results_are_visible_to_student(db, exam.id) is False

    approve_answer_sheet(db, answer_sheet=sheet, reviewer=exam_setup["teacher"])
    assert results_are_visible_to_student(db, exam.id) is False, (
        "approval alone must not expose results"
    )

    publication = publish_results(
        db, examination=exam, publisher=exam_setup["teacher"], notes="Final"
    )
    assert results_are_visible_to_student(db, exam.id) is True
    assert publication.version == 1
    assert publication.sheets_published == 1
    assert publication.published_by == exam_setup["teacher"].id
    assert exam.status == ExamStatus.PUBLISHED.value
    assert sheet.status == SheetStatus.PUBLISHED.value
    # Totals are frozen at publication time.
    snapshot = publication.snapshot["results"][0]
    assert snapshot["total_awarded"] == pytest.approx(15.0)
    assert snapshot["roll_number"] == exam_setup["student"].roll_number


def test_double_publication_rejected(db, exam_setup):
    sheet = _evaluated_sheet(db, exam_setup)
    approve_answer_sheet(db, answer_sheet=sheet, reviewer=exam_setup["teacher"])
    publish_results(
        db, examination=exam_setup["examination"], publisher=exam_setup["teacher"]
    )
    with pytest.raises(ConflictError):
        publish_results(
            db, examination=exam_setup["examination"], publisher=exam_setup["teacher"]
        )


def test_marks_cannot_change_after_publication(db, exam_setup):
    sheet = _evaluated_sheet(db, exam_setup)
    approve_answer_sheet(db, answer_sheet=sheet, reviewer=exam_setup["teacher"])
    publish_results(
        db, examination=exam_setup["examination"], publisher=exam_setup["teacher"]
    )
    evaluation = db.scalars(
        select(Evaluation).where(Evaluation.is_current.is_(True)).limit(1)
    ).first()
    with pytest.raises(WorkflowStateError) as exc:
        override_marks(
            db, evaluation=evaluation, reviewer=exam_setup["teacher"], awarded_marks=10.0
        )
    assert "already been published" in exc.value.message


def test_revocation_reopens_the_examination(db, exam_setup):
    sheet = _evaluated_sheet(db, exam_setup)
    approve_answer_sheet(db, answer_sheet=sheet, reviewer=exam_setup["teacher"])
    publication = publish_results(
        db, examination=exam_setup["examination"], publisher=exam_setup["teacher"]
    )
    revoke_publication(
        db, publication=publication, actor=exam_setup["admin"],
        reason="Re-check requested for question 2",
    )
    assert publication.is_active is False
    assert publication.revoked_by == exam_setup["admin"].id
    assert results_are_visible_to_student(db, exam_setup["examination"].id) is False
    assert sheet.status == SheetStatus.APPROVED.value
    assert exam_setup["examination"].status == ExamStatus.REVIEW.value
    # Marks are editable again after revocation.
    evaluation = db.scalars(
        select(Evaluation).where(Evaluation.is_current.is_(True)).limit(1)
    ).first()
    override_marks(
        db, evaluation=evaluation, reviewer=exam_setup["teacher"], awarded_marks=9.0
    )


def test_override_returns_sheet_to_review_and_clears_approval(db, exam_setup):
    sheet = _evaluated_sheet(db, exam_setup)
    approve_answer_sheet(db, answer_sheet=sheet, reviewer=exam_setup["teacher"])
    assert sheet.approved_by is not None

    evaluation = db.scalars(
        select(Evaluation).where(Evaluation.is_current.is_(True)).limit(1)
    ).first()
    override_marks(
        db, evaluation=evaluation, reviewer=exam_setup["teacher"], awarded_marks=6.0
    )
    assert sheet.status == SheetStatus.UNDER_REVIEW.value
    assert sheet.approved_by is None, "a mark change must invalidate the sign-off"
    totals = compute_sheet_totals(db, sheet)
    assert totals.total_awarded == pytest.approx(13.0)
