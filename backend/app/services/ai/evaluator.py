"""Question-wise evaluation service (Phases 5, 7, 8).

One answer, one request. Never a whole answer sheet in one call: a single
question's rubric fits comfortably in context, the per-question marks are
auditable, and a failure retries one answer rather than thirty.

Marks awarded here are never final. Every evaluation is written with
``is_current`` / ``supersedes_id`` so the chain from the first AI pass to the
teacher's final figure is reconstructable, and nothing becomes visible to a
student until a human publishes it.
"""
from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AINotConfiguredError, NotFoundError, WorkflowStateError
from app.core.logging import get_logger, log_event
from app.db.enums import (
    AIOperation, EvaluationSource, EvaluationStatus, OCRStatus,
)
from app.db.models import (
    AIUsageLog, Evaluation, Examination, MarkingRubric, Question, ScoreComponent,
    StudentAnswer, Subject,
)
from app.schemas.evaluation import (
    EvaluationResponse, QualityCheckResponse, validate_evaluation,
)
from app.services.ai.base import AICallResult, LLMProvider
from app.services.ai.provider import get_ai_client
from app.services.ai.prompts import (
    EVALUATION_PROMPT_VERSION, EVALUATION_SYSTEM_PROMPT,
    QUALITY_CHECK_PROMPT_VERSION, QUALITY_CHECK_SYSTEM_PROMPT,
    build_evaluation_user_message, build_quality_check_user_message,
)

logger = get_logger(__name__)


@dataclass
class EvaluationContext:
    """Everything one evaluation request needs, gathered in one query pass."""

    student_answer: StudentAnswer
    question: Question
    examination: Examination
    subject: Subject
    rubric: Optional[MarkingRubric]
    answer_text: str
    text_source: str
    page_evidence: List[Dict[str, Any]]

    @property
    def rubric_criteria(self) -> List[Dict[str, Any]]:
        if self.rubric and self.rubric.criteria:
            return list(self.rubric.criteria)
        # No rubric configured: fall back to a single whole-answer criterion so
        # the model still has a defined contract, and flag it for review.
        return [
            {
                "criterion": "Overall answer quality",
                "maximum_marks": self.question.maximum_marks,
                "expected_points": list(self.question.expected_concepts or []),
                "guidance": (
                    "No teacher-approved rubric is configured for this question. "
                    "Grade conservatively and request manual review."
                ),
            }
        ]


def build_context(db: Session, student_answer: StudentAnswer) -> EvaluationContext:
    question = db.get(Question, student_answer.question_id)
    if question is None:
        raise NotFoundError("Question not found for this answer")
    examination = db.get(Examination, student_answer.examination_id)
    if examination is None:
        raise NotFoundError("Examination not found for this answer")
    subject = db.get(Subject, examination.subject_id)
    if subject is None:
        raise NotFoundError("Subject not found for this examination")

    rubric = db.scalars(
        select(MarkingRubric)
        .where(
            MarkingRubric.question_id == question.id,
            MarkingRubric.is_current.is_(True),
        )
        .limit(1)
    ).first()

    corrected = (student_answer.corrected_text or "").strip()
    if corrected:
        answer_text, text_source = corrected, "teacher_corrected"
    else:
        answer_text, text_source = (student_answer.ocr_text or "").strip(), "ocr"

    evidence = [
        {
            "page_number": ev.sequence,
            "region_id": ev.region_id,
            "confidence": ev.confidence,
            "text_snippet": ev.text_snippet,
        }
        for ev in (student_answer.evidence or [])
    ][:12]

    return EvaluationContext(
        student_answer=student_answer,
        question=question,
        examination=examination,
        subject=subject,
        rubric=rubric,
        answer_text=answer_text,
        text_source=text_source,
        page_evidence=evidence,
    )


def _record_usage(
    db: Session,
    call: AICallResult,
    *,
    operation: AIOperation,
    college_id: Optional[uuid.UUID],
    examination_id: Optional[uuid.UUID],
    evaluation_id: Optional[uuid.UUID] = None,
    job_id: Optional[uuid.UUID] = None,
) -> AIUsageLog:
    """Persist one row per API call (Phase 14) regardless of outcome.

    Failed calls cost money too, so they are logged; omitting them would make
    the cost dashboard understate real spend.
    """
    usage = AIUsageLog(
        college_id=college_id,
        examination_id=examination_id,
        evaluation_id=evaluation_id,
        job_id=job_id,
        **{k: v for k, v in call.usage_log_fields().items() if k != "operation"},
        operation=operation.value,
    )
    db.add(usage)
    return usage


def _mark_previous_superseded(db: Session, student_answer_id: uuid.UUID) -> Optional[Evaluation]:
    previous = db.scalars(
        select(Evaluation)
        .where(
            Evaluation.student_answer_id == student_answer_id,
            Evaluation.is_current.is_(True),
        )
        .order_by(Evaluation.attempt.desc())
    ).first()
    if previous is not None:
        previous.is_current = False
        if previous.status == EvaluationStatus.COMPLETED.value:
            previous.status = EvaluationStatus.SUPERSEDED.value
        # Flush the demotion before the caller inserts the replacement.
        # Migration 0007 declares a partial unique index on
        # (student_answer_id) WHERE is_current, so two current evaluations
        # must never exist even momentarily inside a transaction. SQLAlchemy
        # happens to order UPDATEs before INSERTs in one flush, but relying on
        # that would make the schema depend on an implementation detail.
        db.flush()
    return previous


def _next_attempt(db: Session, student_answer_id: uuid.UUID) -> int:
    rows = db.scalars(
        select(Evaluation.attempt).where(
            Evaluation.student_answer_id == student_answer_id,
            Evaluation.source == EvaluationSource.AI_PRIMARY.value,
        )
    ).all()
    return (max(rows) + 1) if rows else 1


def should_run_quality_check(
    evaluation: Evaluation, *, settings: Optional[Settings] = None
) -> Tuple[bool, str]:
    """Decide whether this evaluation earns a Level-2 check.

    Phase 8 says to use Level 2 "selectively to manage API cost", so this is a
    targeted sample rather than a blanket second pass: everything low-confidence
    or already suspect is always checked, plus a random fraction of the rest to
    keep an unbiased estimate of agreement on the easy cases.
    """
    settings = settings or get_settings()
    if evaluation.manual_review_required:
        return True, "primary evaluation requested manual review"
    confidence = evaluation.evaluation_confidence
    if confidence is not None and confidence < settings.QC_LOW_CONFIDENCE_THRESHOLD:
        return True, f"confidence {confidence:.2f} below {settings.QC_LOW_CONFIDENCE_THRESHOLD}"
    if evaluation.validation_errors:
        return True, "primary response failed validation"
    # Full marks and zero marks are the two awards most often disputed.
    if evaluation.maximum_marks > 0:
        ratio = evaluation.awarded_marks / evaluation.maximum_marks
        if ratio in (0.0, 1.0):
            return True, "award is at the top or bottom of the range"
    if random.random() < settings.QC_SAMPLE_RATE:  # noqa: S311 - sampling, not crypto
        return True, f"random sample ({settings.QC_SAMPLE_RATE:.0%})"
    return False, "not sampled"


def evaluate_answer(
    db: Session,
    student_answer: StudentAnswer,
    *,
    requested_by: Optional[uuid.UUID] = None,
    job_id: Optional[uuid.UUID] = None,
    client: Optional[LLMProvider] = None,
    settings: Optional[Settings] = None,
    run_quality_check: Optional[bool] = None,
) -> Evaluation:
    """Evaluate one answer and persist the result.

    Always returns an ``Evaluation`` row. A provider failure or an invalid
    model response produces a row whose status routes the answer to manual
    review - it does not produce a mark, and it does not raise.
    """
    settings = settings or get_settings()
    client = client or get_ai_client()
    # Raises AINotConfiguredError naming the provider's own variables, so the
    # message is right whichever provider is selected.
    client.require_configured("AI evaluation")

    context = build_context(db, student_answer)
    question = context.question
    attempt = _next_attempt(db, student_answer.id)
    _mark_previous_superseded(db, student_answer.id)

    evaluation = Evaluation(
        college_id=student_answer.college_id,
        examination_id=student_answer.examination_id,
        student_answer_id=student_answer.id,
        question_id=question.id,
        rubric_id=context.rubric.id if context.rubric else None,
        created_by=requested_by,
        attempt=attempt,
        source=EvaluationSource.AI_PRIMARY.value,
        status=EvaluationStatus.RUNNING.value,
        is_current=True,
        maximum_marks=question.maximum_marks,
        awarded_marks=0.0,
        model_id=client.model,
        prompt_version=EVALUATION_PROMPT_VERSION,
        rubric_version=context.rubric.version if context.rubric else None,
        ocr_confidence_at_evaluation=student_answer.ocr_confidence,
    )
    db.add(evaluation)
    db.flush()

    # --- Unevaluable inputs are handled before spending a request ----------
    blocker = _unevaluable_reason(context)
    if blocker is not None:
        evaluation.status = EvaluationStatus.NEEDS_MANUAL_REVIEW.value
        evaluation.manual_review_required = True
        evaluation.review_reasons = [blocker]
        evaluation.feedback_english = blocker
        evaluation.awarded_marks = 0.0
        db.flush()
        log_event(
            logger, "evaluation_skipped",
            answer=str(student_answer.id), reason=blocker,
        )
        return evaluation

    user_message = build_evaluation_user_message(
        question_id=str(question.id),
        subject_name=context.subject.name,
        discipline=context.subject.discipline,
        examination_title=context.examination.title,
        semester=context.examination.semester,
        question_number=question.question_number,
        question_text=question.question_text_hindi or question.question_text,
        question_type=question.question_type,
        maximum_marks=question.maximum_marks,
        rubric_criteria=context.rubric_criteria,
        rubric_guidance=context.rubric.evaluation_guidance if context.rubric else None,
        model_answer=question.model_answer,
        expected_concepts=list(question.expected_concepts or []),
        acceptable_alternatives=list(question.acceptable_alternatives or []),
        student_answer_text=context.answer_text,
        ocr_confidence=student_answer.ocr_confidence,
        ocr_status=student_answer.ocr_status,
        text_source=context.text_source,
        page_evidence=context.page_evidence,
        expected_word_count=question.expected_word_count,
    )

    call = client.call_structured(
        system_prompt=EVALUATION_SYSTEM_PROMPT,
        user_content=user_message,
        response_model=EvaluationResponse,
        operation=AIOperation.EVALUATION.value,
        prompt_version=EVALUATION_PROMPT_VERSION,
    )

    evaluation.model_id = call.model_id
    evaluation.request_id = call.request_id
    _record_usage(
        db, call,
        operation=AIOperation.EVALUATION,
        college_id=student_answer.college_id,
        examination_id=student_answer.examination_id,
        evaluation_id=evaluation.id,
        job_id=job_id,
    )

    if not call.success or call.parsed is None:
        evaluation.status = EvaluationStatus.FAILED.value
        evaluation.manual_review_required = True
        evaluation.review_reasons = [
            f"AI evaluation failed ({call.error_code}): {call.error_message}"
        ]
        evaluation.validation_errors = call.validation_errors
        db.flush()
        return evaluation

    response: EvaluationResponse = call.parsed
    validation = validate_evaluation(
        response,
        expected_question_id=question.id,
        rubric_criteria=context.rubric_criteria,
        question_maximum_marks=question.maximum_marks,
    )
    evaluation.raw_response = response.model_dump()
    evaluation.validation_errors = validation.errors + [
        f"warning: {w}" for w in validation.warnings
    ]

    if not validation.is_valid:
        # A response that contradicts the rubric is not a mark. Record it for
        # inspection and hand the answer to a human.
        evaluation.status = EvaluationStatus.REJECTED.value
        evaluation.manual_review_required = True
        evaluation.awarded_marks = 0.0
        evaluation.review_reasons = [
            "AI response failed rubric validation and was not accepted as a mark"
        ] + validation.errors
        db.flush()
        log_event(
            logger, "evaluation_rejected",
            answer=str(student_answer.id), errors=len(validation.errors),
        )
        return evaluation

    evaluation.awarded_marks = round(response.awarded_marks, 2)
    evaluation.strengths = list(response.strengths)
    evaluation.missing_concepts = list(response.missing_concepts)
    evaluation.incorrect_concepts = list(response.incorrect_concepts)
    evaluation.feedback_hindi = response.feedback_hindi
    evaluation.feedback_english = response.feedback_english
    evaluation.evaluation_confidence = response.evaluation_confidence
    evaluation.manual_review_required = response.manual_review_required
    evaluation.review_reasons = list(response.review_reasons) + [
        f"warning: {w}" for w in validation.warnings
    ]
    evaluation.status = (
        EvaluationStatus.NEEDS_MANUAL_REVIEW.value
        if response.manual_review_required
        else EvaluationStatus.COMPLETED.value
    )

    for index, criterion in enumerate(response.criterion_scores):
        db.add(
            ScoreComponent(
                college_id=student_answer.college_id,
                evaluation_id=evaluation.id,
                sequence=index,
                criterion=criterion.criterion,
                maximum_marks=criterion.maximum_marks,
                awarded_marks=criterion.awarded_marks,
                evidence=criterion.evidence,
                feedback=criterion.feedback,
            )
        )
    db.flush()

    do_qc = run_quality_check
    if do_qc is None:
        do_qc, reason = should_run_quality_check(evaluation, settings=settings)
    else:
        reason = "explicitly requested"
    if do_qc:
        quality_check(
            db, evaluation, context=context, client=client, settings=settings,
            job_id=job_id, trigger_reason=reason,
        )

    log_event(
        logger, "evaluation_completed",
        answer=str(student_answer.id), marks=evaluation.awarded_marks,
        max_marks=evaluation.maximum_marks, confidence=evaluation.evaluation_confidence,
        status=evaluation.status, qc=do_qc,
    )
    return evaluation


def _unevaluable_reason(context: EvaluationContext) -> Optional[str]:
    """Why this answer cannot be sent to the model, if it cannot.

    Crucially, none of these produce a zero: an answer that could not be read
    is not an answer that was wrong (Phase 4).
    """
    answer = context.student_answer
    if answer.ocr_status == OCRStatus.NOT_CONFIGURED.value and not (
        answer.corrected_text or ""
    ).strip():
        return (
            "OCR is not configured and no manual transcription has been entered, "
            "so there is no answer text to evaluate. Transcribe the answer in the "
            "OCR review screen."
        )
    if answer.is_illegible and not (answer.corrected_text or "").strip():
        return (
            "This answer was marked illegible and has no manual transcription. "
            "A teacher must transcribe or mark it before it can be graded."
        )
    if not context.answer_text.strip():
        if not answer.is_attempted:
            return None  # a genuine non-attempt is legitimately zero
        return (
            "No answer text is available for this question. Confirm whether the "
            "student attempted it, or transcribe the answer manually."
        )
    if context.rubric is None:
        # Not a blocker - evaluation proceeds with a whole-answer criterion -
        # but it is surfaced as a configuration warning on the result.
        return None
    return None


def quality_check(
    db: Session,
    evaluation: Evaluation,
    *,
    context: Optional[EvaluationContext] = None,
    client: Optional[LLMProvider] = None,
    settings: Optional[Settings] = None,
    job_id: Optional[uuid.UUID] = None,
    trigger_reason: str = "",
) -> Evaluation:
    """Level-2 independent check (Phase 8).

    Model scores are deliberately *not* averaged. A material disagreement flags
    the answer for a human, because two models agreeing on a wrong mark and two
    models splitting the difference are both worse than a teacher looking at it.
    """
    settings = settings or get_settings()
    client = client or get_ai_client()
    if not client.is_configured:
        return evaluation

    student_answer = db.get(StudentAnswer, evaluation.student_answer_id)
    if student_answer is None:
        return evaluation
    context = context or build_context(db, student_answer)

    criterion_marks = [
        {
            "criterion": sc.criterion,
            "awarded_marks": sc.awarded_marks,
            "maximum_marks": sc.maximum_marks,
        }
        for sc in evaluation.score_components
    ]

    call = client.call_structured(
        system_prompt=QUALITY_CHECK_SYSTEM_PROMPT,
        user_content=build_quality_check_user_message(
            question_id=str(evaluation.question_id),
            question_text=context.question.question_text_hindi
            or context.question.question_text,
            maximum_marks=evaluation.maximum_marks,
            rubric_criteria=context.rubric_criteria,
            student_answer_text=context.answer_text,
            primary_awarded_marks=evaluation.awarded_marks,
            primary_criterion_marks=criterion_marks,
            ocr_confidence=student_answer.ocr_confidence,
        ),
        response_model=QualityCheckResponse,
        operation=AIOperation.QUALITY_CHECK.value,
        prompt_version=QUALITY_CHECK_PROMPT_VERSION,
        model_override=settings.qc_model,
    )

    _record_usage(
        db, call,
        operation=AIOperation.QUALITY_CHECK,
        college_id=evaluation.college_id,
        examination_id=evaluation.examination_id,
        evaluation_id=evaluation.id,
        job_id=job_id,
    )

    evaluation.qc_performed = True
    if not call.success or call.parsed is None:
        evaluation.qc_notes = (
            f"Quality check could not be completed ({call.error_code}). "
            f"Primary evaluation is unchanged."
        )
        db.flush()
        return evaluation

    qc: QualityCheckResponse = call.parsed
    delta = round(qc.suggested_marks - evaluation.awarded_marks, 2)
    agrees = (
        qc.rubric_followed
        and qc.marks_supported_by_evidence
        and qc.scoring_internally_consistent
        and abs(delta) <= settings.QC_DISAGREEMENT_MARK_THRESHOLD
        and not qc.overlooked_valid_concepts
    )

    evaluation.qc_agrees = agrees
    evaluation.qc_mark_delta = delta
    notes = [f"Quality check triggered: {trigger_reason}." if trigger_reason else ""]
    notes.append(
        f"Independent reviewer would award {qc.suggested_marks} "
        f"(primary awarded {evaluation.awarded_marks}, delta {delta:+.2f})."
    )
    if qc.overlooked_valid_concepts:
        notes.append(
            "Possibly overlooked: " + "; ".join(qc.overlooked_valid_concepts)
        )
    if qc.disagreement_reason:
        notes.append(f"Reason: {qc.disagreement_reason}")
    evaluation.qc_notes = " ".join(n for n in notes if n)

    if not agrees or qc.recommend_manual_review:
        evaluation.manual_review_required = True
        reasons = list(evaluation.review_reasons or [])
        reasons.append(
            f"Independent quality check disagrees: suggested {qc.suggested_marks} "
            f"vs awarded {evaluation.awarded_marks} (delta {delta:+.2f})"
        )
        if qc.overlooked_valid_concepts:
            reasons.append(
                "Quality check flagged overlooked concepts: "
                + "; ".join(qc.overlooked_valid_concepts)
            )
        evaluation.review_reasons = reasons
        if evaluation.status == EvaluationStatus.COMPLETED.value:
            evaluation.status = EvaluationStatus.QC_FLAGGED.value

    db.flush()
    log_event(
        logger, "quality_check_done",
        evaluation=str(evaluation.id), agrees=agrees, delta=delta,
        suggested=qc.suggested_marks, awarded=evaluation.awarded_marks,
    )
    return evaluation
