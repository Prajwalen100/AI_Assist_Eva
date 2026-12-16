"""Teacher review, mark override and result publication (Phases 8L3, 13).

The authority rule this module enforces: **the model never decides a final
mark, and never publishes anything.** Every figure a student eventually sees
passed through a human who had the power to change it.

Mechanically that means:

* A teacher override is a new ``evaluations`` row with source
  ``teacher_override``, not an edit of the AI's row. The AI's figure stays on
  record for the audit trail and for the accuracy benchmark.
* ``answer_sheets.approved_by`` must be a real user before a sheet counts.
* ``result_publications`` can only be created by a user with
  ``can_publish_results``, and student-facing reads are gated on an active row.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import (
    ConflictError, NotFoundError, PermissionDeniedError, ValidationError,
    WorkflowStateError,
)
from app.core.logging import get_logger, log_event
from app.db.enums import (
    EvaluationSource, EvaluationStatus, ExamStatus, ReviewActionType,
    ReviewDecision, SheetStatus, is_sign_in_role,
)
from app.db.models import (
    AnswerSheet, Evaluation, EvaluationReview, Examination, MarkingRubric,
    Question, ResultPublication, ReviewAction, ScoreComponent, Student,
    StudentAnswer, User,
)
from app.services import audit
from app.services.exam.scoring import compute_sheet_totals, refresh_sheet_total

logger = get_logger(__name__)


def _log_action(
    db: Session,
    *,
    actor: User,
    action_type: ReviewActionType,
    college_id: uuid.UUID,
    review_id: Optional[uuid.UUID] = None,
    marks_before: Optional[float] = None,
    marks_after: Optional[float] = None,
    note: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> ReviewAction:
    entry = ReviewAction(
        college_id=college_id,
        evaluation_review_id=review_id,
        actor_id=actor.id,
        action_type=action_type.value,
        marks_before=marks_before,
        marks_after=marks_after,
        note=note,
        payload=payload or {},
    )
    db.add(entry)
    return entry


def _next_attempt(db: Session, student_answer_id: uuid.UUID) -> int:
    """One past the highest attempt recorded for this answer."""
    highest = db.scalar(
        select(func.max(Evaluation.attempt)).where(
            Evaluation.student_answer_id == student_answer_id
        )
    )
    return int(highest or 0) + 1


def override_marks(
    db: Session,
    *,
    evaluation: Evaluation,
    reviewer: User,
    awarded_marks: Optional[float] = None,
    criterion_marks: Optional[Dict[str, float]] = None,
    comment: Optional[str] = None,
    request_context: Optional[Dict[str, Any]] = None,
) -> Evaluation:
    """Record a teacher's mark decision as a new, authoritative evaluation.

    ``criterion_marks`` maps criterion name -> marks. When supplied, the total
    is derived from it so the breakdown and the total can never disagree.
    """
    question = db.get(Question, evaluation.question_id)
    if question is None:
        raise NotFoundError("Question not found for this evaluation")

    answer = db.get(StudentAnswer, evaluation.student_answer_id)
    if answer is None:
        raise NotFoundError("Answer not found for this evaluation")
    sheet = db.get(AnswerSheet, answer.answer_sheet_id)
    if sheet is None:
        raise NotFoundError("Answer sheet not found")
    if sheet.status == SheetStatus.PUBLISHED.value:
        raise WorkflowStateError(
            "This answer sheet has already been published. Revoke the "
            "publication before changing marks.",
            details={"answer_sheet_id": str(sheet.id)},
        )

    components = list(evaluation.score_components or [])
    if criterion_marks:
        known = {c.criterion for c in components}
        unknown = set(criterion_marks) - known
        if unknown:
            raise ValidationError(
                f"Unknown criteria for this evaluation: {', '.join(sorted(unknown))}",
                details={"valid_criteria": sorted(known)},
            )
        for component in components:
            if component.criterion in criterion_marks:
                value = float(criterion_marks[component.criterion])
                if value < 0 or value > component.maximum_marks + 0.011:
                    raise ValidationError(
                        f"Criterion '{component.criterion}': {value} is outside "
                        f"0 - {component.maximum_marks}",
                    )
        resolved_total = round(
            sum(
                criterion_marks.get(c.criterion, c.awarded_marks) for c in components
            ),
            2,
        )
    elif awarded_marks is not None:
        resolved_total = round(float(awarded_marks), 2)
    else:
        raise ValidationError(
            "Provide either awarded_marks or criterion_marks to change a mark"
        )

    if resolved_total < 0:
        raise ValidationError("Marks cannot be negative")
    if resolved_total > question.maximum_marks + 0.011:
        raise ValidationError(
            f"{resolved_total} exceeds the question maximum of "
            f"{question.maximum_marks}",
            details={"maximum_marks": question.maximum_marks},
        )

    previous_marks = evaluation.awarded_marks
    evaluation.is_current = False
    if evaluation.status == EvaluationStatus.COMPLETED.value:
        evaluation.status = EvaluationStatus.SUPERSEDED.value

    override = Evaluation(
        college_id=evaluation.college_id,
        examination_id=evaluation.examination_id,
        student_answer_id=evaluation.student_answer_id,
        question_id=evaluation.question_id,
        rubric_id=evaluation.rubric_id,
        supersedes_id=evaluation.id,
        created_by=reviewer.id,
        # The next attempt number, not the superseded row's. evaluations has a
        # unique constraint on (student_answer_id, attempt, source), so reusing
        # it collided the moment a teacher corrected the same answer twice -
        # the second correction of any mark, and the first correction of a mark
        # that was entered manually, both failed on it.
        attempt=_next_attempt(db, evaluation.student_answer_id),
        source=EvaluationSource.TEACHER_OVERRIDE.value,
        status=EvaluationStatus.COMPLETED.value,
        is_current=True,
        maximum_marks=question.maximum_marks,
        awarded_marks=resolved_total,
        strengths=list(evaluation.strengths or []),
        missing_concepts=list(evaluation.missing_concepts or []),
        incorrect_concepts=list(evaluation.incorrect_concepts or []),
        feedback_hindi=evaluation.feedback_hindi,
        feedback_english=evaluation.feedback_english,
        # A human decision carries full confidence by definition.
        evaluation_confidence=1.0,
        manual_review_required=False,
        review_reasons=[],
        model_id=evaluation.model_id,
        prompt_version=evaluation.prompt_version,
        rubric_version=evaluation.rubric_version,
        ocr_confidence_at_evaluation=evaluation.ocr_confidence_at_evaluation,
        raw_response={
            "teacher_override": True,
            "previous_awarded_marks": previous_marks,
            "previous_evaluation_id": str(evaluation.id),
            "comment": comment,
        },
    )
    db.add(override)
    db.flush()

    for component in components:
        db.add(
            ScoreComponent(
                college_id=evaluation.college_id,
                evaluation_id=override.id,
                sequence=component.sequence,
                criterion=component.criterion,
                maximum_marks=component.maximum_marks,
                awarded_marks=(
                    float(criterion_marks[component.criterion])
                    if criterion_marks and component.criterion in criterion_marks
                    else component.awarded_marks
                ),
                evidence=component.evidence,
                feedback=component.feedback,
                teacher_awarded_marks=(
                    float(criterion_marks[component.criterion])
                    if criterion_marks and component.criterion in criterion_marks
                    else None
                ),
            )
        )

    review = EvaluationReview(
        college_id=evaluation.college_id,
        evaluation_id=override.id,
        answer_sheet_id=sheet.id,
        reviewer_id=reviewer.id,
        decision=(
            ReviewDecision.MARKS_MODIFIED.value
            if abs(resolved_total - previous_marks) > 0.011
            else ReviewDecision.APPROVED.value
        ),
        original_marks=previous_marks,
        final_marks=resolved_total,
        comment=comment,
        reviewed_at=datetime.now(timezone.utc),
    )
    db.add(review)
    db.flush()

    _log_action(
        db,
        actor=reviewer,
        action_type=ReviewActionType.MARKS_CHANGED,
        college_id=evaluation.college_id,
        review_id=review.id,
        marks_before=previous_marks,
        marks_after=resolved_total,
        note=comment,
        payload={
            "evaluation_id": str(override.id),
            "superseded_evaluation_id": str(evaluation.id),
            "criterion_marks": criterion_marks or {},
        },
    )
    audit.record(
        db,
        action="evaluation.marks_overridden",
        entity_type="evaluation",
        entity_id=override.id,
        actor=reviewer,
        college_id=evaluation.college_id,
        summary=(
            f"Marks changed from {previous_marks} to {resolved_total} for "
            f"question {question.question_number}"
        ),
        before_state={"awarded_marks": previous_marks},
        after_state={"awarded_marks": resolved_total},
        request_context=request_context,
    )

    if sheet.status in (SheetStatus.EVALUATED.value, SheetStatus.UNDER_REVIEW.value,
                        SheetStatus.APPROVED.value):
        sheet.status = SheetStatus.UNDER_REVIEW.value
        sheet.approved_by = None
        sheet.approved_at = None
    refresh_sheet_total(db, sheet)

    log_event(
        logger, "marks_overridden",
        evaluation=str(override.id), question=question.question_number,
        before=previous_marks, after=resolved_total, reviewer=str(reviewer.id),
    )
    return override


def record_manual_marks(
    db: Session,
    *,
    student_answer: StudentAnswer,
    reviewer: User,
    criterion_marks: Optional[Dict[str, float]] = None,
    awarded_marks: Optional[float] = None,
    feedback_hindi: Optional[str] = None,
    comment: Optional[str] = None,
    request_context: Optional[Dict[str, Any]] = None,
) -> Evaluation:
    """Record a teacher's marks for an answer the AI never evaluated.

    ``override_marks`` amends an existing evaluation. This creates the first
    one. It is the path that keeps the platform usable when no provider key
    or OCR provider is configured, and after an evaluation failed outright:
    without it a teacher could transcribe an answer and then have no way to
    award a mark for it, which would make a correctly-reported
    ``AI_NOT_CONFIGURED`` state a dead end rather than a degraded one.

    The row is written with ``source = teacher_override`` so that no manual
    mark can ever be mistaken for a model's output in the audit history.
    """
    question = db.get(Question, student_answer.question_id)
    if question is None:
        raise NotFoundError("Question not found for this answer")
    sheet = db.get(AnswerSheet, student_answer.answer_sheet_id)
    if sheet is None:
        raise NotFoundError("Answer sheet not found")
    if sheet.status == SheetStatus.PUBLISHED.value:
        raise WorkflowStateError(
            "This answer sheet has already been published. Revoke the "
            "publication before entering marks.",
            details={"answer_sheet_id": str(sheet.id)},
        )

    existing = db.scalars(
        select(Evaluation).where(
            Evaluation.student_answer_id == student_answer.id,
            Evaluation.is_current.is_(True),
        )
    ).first()
    if existing is not None:
        # Amending an existing mark is override_marks' job; doing it here
        # would bypass the supersedes_id chain and lose the history.
        raise WorkflowStateError(
            "This answer already has an evaluation; use the marks endpoint "
            "for that evaluation to change it.",
            details={"evaluation_id": str(existing.id)},
        )

    rubric = db.scalars(
        select(MarkingRubric).where(
            MarkingRubric.question_id == question.id,
            MarkingRubric.is_current.is_(True),
        )
    ).first()
    criteria = list(rubric.criteria) if rubric else []

    if criterion_marks:
        known = {str(c.get("criterion")) for c in criteria}
        unknown = set(criterion_marks) - known
        if unknown:
            raise ValidationError(
                f"Unknown criteria for this question: "
                f"{', '.join(sorted(unknown))}",
                details={"valid_criteria": sorted(known)},
            )
        for entry in criteria:
            name = str(entry.get("criterion"))
            if name in criterion_marks:
                value = float(criterion_marks[name])
                ceiling = float(entry.get("maximum_marks") or 0.0)
                if value < 0 or value > ceiling + 0.011:
                    raise ValidationError(
                        f"Criterion '{name}': {value} is outside 0 - {ceiling}"
                    )
        resolved_total = round(sum(criterion_marks.values()), 2)
    elif awarded_marks is not None:
        resolved_total = round(float(awarded_marks), 2)
    else:
        raise ValidationError(
            "Provide either awarded_marks or criterion_marks"
        )

    if resolved_total < 0:
        raise ValidationError("Marks cannot be negative")
    if resolved_total > question.maximum_marks + 0.011:
        raise ValidationError(
            f"{resolved_total} exceeds the question maximum of "
            f"{question.maximum_marks}",
            details={"maximum_marks": question.maximum_marks},
        )

    evaluation = Evaluation(
        college_id=student_answer.college_id,
        examination_id=student_answer.examination_id,
        student_answer_id=student_answer.id,
        question_id=question.id,
        rubric_id=rubric.id if rubric else None,
        created_by=reviewer.id,
        attempt=1,
        source=EvaluationSource.TEACHER_OVERRIDE.value,
        status=EvaluationStatus.COMPLETED.value,
        is_current=True,
        maximum_marks=question.maximum_marks,
        awarded_marks=resolved_total,
        feedback_hindi=feedback_hindi,
        evaluation_confidence=1.0,
        manual_review_required=False,
        review_reasons=[],
        # No model produced this, so the model columns stay null rather than
        # being filled with the configured model id.
        raw_response={
            "teacher_manual_entry": True,
            "comment": comment,
            "reason": "Marks entered by a teacher without AI evaluation.",
        },
    )
    db.add(evaluation)
    db.flush()

    for entry in criteria:
        name = str(entry.get("criterion"))
        ceiling = float(entry.get("maximum_marks") or 0.0)
        awarded = float((criterion_marks or {}).get(name, 0.0))
        db.add(
            ScoreComponent(
                college_id=evaluation.college_id,
                evaluation_id=evaluation.id,
                criterion=name,
                maximum_marks=ceiling,
                awarded_marks=awarded,
                teacher_awarded_marks=awarded,
            )
        )

    _log_action(
        db,
        actor=reviewer,
        action_type=ReviewActionType.MARKS_CHANGED,
        college_id=evaluation.college_id,
        marks_before=None,
        marks_after=resolved_total,
        note=comment,
        payload={
            "manual_entry": True,
            "evaluation_id": str(evaluation.id),
            "question_number": question.question_number,
        },
    )
    audit.record(
        db,
        action="evaluation.marks_entered",
        entity_type="evaluation",
        entity_id=evaluation.id,
        actor=reviewer,
        college_id=evaluation.college_id,
        summary=(
            f"Entered {resolved_total}/{question.maximum_marks} for question "
            f"{question.question_number} without an AI evaluation"
        ),
        request_context=request_context,
    )
    refresh_sheet_total(db, sheet)
    log_event(
        logger, "manual_marks_recorded",
        evaluation=str(evaluation.id), question=question.question_number,
        awarded=resolved_total,
    )
    return evaluation


def add_review_comment(
    db: Session,
    *,
    evaluation: Evaluation,
    reviewer: User,
    comment: str,
) -> EvaluationReview:
    answer = db.get(StudentAnswer, evaluation.student_answer_id)
    review = EvaluationReview(
        college_id=evaluation.college_id,
        evaluation_id=evaluation.id,
        answer_sheet_id=answer.answer_sheet_id if answer else None,
        reviewer_id=reviewer.id,
        decision=ReviewDecision.PENDING.value,
        original_marks=evaluation.awarded_marks,
        final_marks=evaluation.awarded_marks,
        comment=comment,
        reviewed_at=datetime.now(timezone.utc),
    )
    db.add(review)
    db.flush()
    _log_action(
        db, actor=reviewer, action_type=ReviewActionType.COMMENT_ADDED,
        college_id=evaluation.college_id, review_id=review.id, note=comment,
    )
    return review


def approve_answer_sheet(
    db: Session,
    *,
    answer_sheet: AnswerSheet,
    reviewer: User,
    remarks: Optional[str] = None,
    request_context: Optional[Dict[str, Any]] = None,
) -> AnswerSheet:
    """Teacher sign-off on a whole sheet.

    Refuses while any counting question is still unevaluated or still flagged,
    so "approved" always means a human actually looked at every mark.
    """
    totals = compute_sheet_totals(db, answer_sheet)
    if totals.pending_questions:
        raise WorkflowStateError(
            f"{totals.pending_questions} question(s) on this sheet have not been "
            f"evaluated yet.",
            details={"pending_questions": totals.pending_questions},
        )

    unresolved = db.scalars(
        select(Evaluation)
        .join(StudentAnswer, Evaluation.student_answer_id == StudentAnswer.id)
        .where(
            StudentAnswer.answer_sheet_id == answer_sheet.id,
            Evaluation.is_current.is_(True),
            Evaluation.manual_review_required.is_(True),
        )
    ).all()
    if unresolved:
        raise WorkflowStateError(
            f"{len(unresolved)} evaluation(s) are still flagged for manual "
            f"review. Resolve or override them before approving the sheet.",
            details={
                "flagged_question_ids": [str(e.question_id) for e in unresolved],
            },
        )

    answer_sheet.status = SheetStatus.APPROVED.value
    answer_sheet.approved_by = reviewer.id
    answer_sheet.approved_at = datetime.now(timezone.utc)
    if remarks:
        answer_sheet.teacher_remarks = remarks
    answer_sheet.total_awarded_marks = totals.total_awarded
    db.flush()

    _log_action(
        db, actor=reviewer, action_type=ReviewActionType.APPROVED,
        college_id=answer_sheet.college_id,
        marks_after=totals.total_awarded, note=remarks,
        payload={"answer_sheet_id": str(answer_sheet.id)},
    )
    audit.record(
        db,
        action="answer_sheet.approved",
        entity_type="answer_sheet",
        entity_id=answer_sheet.id,
        actor=reviewer,
        college_id=answer_sheet.college_id,
        summary=f"Approved with total {totals.total_awarded}/{totals.total_maximum}",
        after_state={"total_awarded_marks": totals.total_awarded},
        request_context=request_context,
    )
    log_event(
        logger, "answer_sheet_approved",
        sheet=str(answer_sheet.id), total=totals.total_awarded,
        reviewer=str(reviewer.id),
    )
    return answer_sheet


def publish_results(
    db: Session,
    *,
    examination: Examination,
    publisher: User,
    notes: Optional[str] = None,
    require_all_approved: bool = True,
    request_context: Optional[Dict[str, Any]] = None,
) -> ResultPublication:
    """Finalise an examination's results.

    Publication is the last gate in the workflow: it freezes the marks, makes
    the examination exportable as final, and writes who did it and when. On a
    teaching-staff-only platform it is no longer the moment a student gains
    sight of a mark - it is the moment the department agrees the marking is
    done, and the point after which a rubric edit can no longer change a
    result retroactively.

    Guarded three ways: the publisher must hold ``can_publish_results``, every
    sheet must carry a human approval, and the totals are frozen into a
    snapshot.
    """
    if not is_sign_in_role(publisher.role):
        raise PermissionDeniedError("This account cannot publish results")
    # The one capability a college can withhold from an individual account
    # without inventing a second role for it.
    if not publisher.can_publish_results:
        raise PermissionDeniedError(
            "You are not authorised to publish results. Ask a colleague who "
            "holds publishing rights, or have the flag set on your account.",
            details={"required_flag": "can_publish_results"},
        )

    sheets: Sequence[AnswerSheet] = db.scalars(
        select(AnswerSheet).where(AnswerSheet.examination_id == examination.id)
    ).all()
    if not sheets:
        raise WorkflowStateError("This examination has no answer sheets to publish")

    unapproved = [
        s for s in sheets
        if s.status not in (SheetStatus.APPROVED.value, SheetStatus.PUBLISHED.value)
    ]
    if unapproved and require_all_approved:
        raise WorkflowStateError(
            f"{len(unapproved)} of {len(sheets)} answer sheets have not been "
            f"approved by a teacher. Results cannot be published until every "
            f"sheet is signed off.",
            details={
                "unapproved_count": len(unapproved),
                "total_sheets": len(sheets),
                "unapproved_sheet_ids": [str(s.id) for s in unapproved[:50]],
            },
        )

    existing = db.scalars(
        select(ResultPublication).where(
            ResultPublication.examination_id == examination.id,
            ResultPublication.is_active.is_(True),
        )
    ).first()
    if existing is not None:
        raise ConflictError(
            "Results for this examination are already published",
            details={"publication_id": str(existing.id), "version": existing.version},
        )

    version = (
        db.scalar(
            select(func.coalesce(func.max(ResultPublication.version), 0)).where(
                ResultPublication.examination_id == examination.id
            )
        )
        or 0
    ) + 1

    publishable = [s for s in sheets if s not in unapproved]
    snapshot_rows = []
    for sheet in publishable:
        totals = compute_sheet_totals(db, sheet)
        student = db.get(Student, sheet.student_id)
        snapshot_rows.append(
            {
                "answer_sheet_id": str(sheet.id),
                "student_id": str(sheet.student_id),
                "roll_number": student.roll_number if student else None,
                "total_awarded": totals.total_awarded,
                "total_maximum": totals.total_maximum,
                "percentage": totals.percentage,
                "approved_by": str(sheet.approved_by) if sheet.approved_by else None,
            }
        )
        sheet.status = SheetStatus.PUBLISHED.value

    now = datetime.now(timezone.utc)
    publication = ResultPublication(
        college_id=examination.college_id,
        examination_id=examination.id,
        published_by=publisher.id,
        version=version,
        is_active=True,
        published_at=now,
        sheets_published=len(publishable),
        notes=notes,
        snapshot={
            "published_at": now.isoformat(),
            "examination_title": examination.title,
            "maximum_marks": examination.maximum_marks,
            "results": snapshot_rows,
        },
    )
    db.add(publication)
    examination.status = ExamStatus.PUBLISHED.value
    db.flush()

    _log_action(
        db, actor=publisher, action_type=ReviewActionType.PUBLISHED,
        college_id=examination.college_id, note=notes,
        payload={
            "examination_id": str(examination.id),
            "publication_id": str(publication.id),
            "sheets_published": len(publishable),
        },
    )
    audit.record(
        db,
        action="examination.results_published",
        entity_type="examination",
        entity_id=examination.id,
        actor=publisher,
        college_id=examination.college_id,
        summary=f"Published {len(publishable)} result(s), version {version}",
        after_state={"version": version, "sheets_published": len(publishable)},
        request_context=request_context,
    )
    log_event(
        logger, "results_published",
        exam=str(examination.id), version=version, sheets=len(publishable),
        publisher=str(publisher.id),
    )
    return publication


def revoke_publication(
    db: Session,
    *,
    publication: ResultPublication,
    actor: User,
    reason: str,
    request_context: Optional[Dict[str, Any]] = None,
) -> ResultPublication:
    """Withdraw published results, e.g. after a successful re-check."""
    if not publication.is_active:
        raise ConflictError("This publication has already been revoked")
    publication.is_active = False
    publication.revoked_at = datetime.now(timezone.utc)
    publication.revoked_by = actor.id

    sheets = db.scalars(
        select(AnswerSheet).where(
            AnswerSheet.examination_id == publication.examination_id,
            AnswerSheet.status == SheetStatus.PUBLISHED.value,
        )
    ).all()
    for sheet in sheets:
        sheet.status = SheetStatus.APPROVED.value

    examination = db.get(Examination, publication.examination_id)
    if examination is not None:
        examination.status = ExamStatus.REVIEW.value

    db.flush()
    audit.record(
        db,
        action="examination.publication_revoked",
        entity_type="result_publication",
        entity_id=publication.id,
        actor=actor,
        college_id=publication.college_id,
        summary=f"Publication v{publication.version} revoked: {reason}",
        request_context=request_context,
    )
    return publication


def active_publication(
    db: Session, examination_id: uuid.UUID
) -> Optional[ResultPublication]:
    return db.scalars(
        select(ResultPublication).where(
            ResultPublication.examination_id == examination_id,
            ResultPublication.is_active.is_(True),
        )
    ).first()


def results_are_visible_to_student(db: Session, examination_id: uuid.UUID) -> bool:
    """The single gate used by every student-facing result read."""
    return active_publication(db, examination_id) is not None
