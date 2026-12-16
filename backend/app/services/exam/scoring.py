"""Score aggregation (Phase 12: "Score aggregation").

Totalling an answer sheet is not a plain sum, because of optional questions: a
paper may print six questions and require any four. Counting all six would both
exceed the paper's maximum and reward attempting extras.

The rule applied here is the one Indian university examination offices use:
within an option group, the student's best ``choose_count`` attempts count and
the rest are recorded but excluded. That is favourable to the student and
matches how a manual examiner totals a script.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.enums import EvaluationStatus, SheetStatus
from app.db.models import (
    AnswerSheet, Evaluation, Examination, Question, StudentAnswer,
)

logger = get_logger(__name__)


@dataclass
class QuestionScore:
    question_id: uuid.UUID
    question_number: str
    maximum_marks: float
    awarded_marks: Optional[float]
    counts_toward_total: bool
    is_evaluated: bool
    needs_review: bool
    option_group: Optional[str] = None
    excluded_reason: Optional[str] = None


@dataclass
class SheetTotals:
    total_awarded: float
    total_maximum: float
    percentage: float
    counted_questions: int
    evaluated_questions: int
    total_questions: int
    pending_questions: int
    needs_review_questions: int
    question_scores: List[QuestionScore] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def is_complete(self) -> bool:
        return self.pending_questions == 0


def current_evaluations(
    db: Session, answer_sheet_id: uuid.UUID
) -> Dict[uuid.UUID, Evaluation]:
    """The live evaluation for each answer on a sheet, keyed by question."""
    rows = db.scalars(
        select(Evaluation)
        .join(StudentAnswer, Evaluation.student_answer_id == StudentAnswer.id)
        .where(
            StudentAnswer.answer_sheet_id == answer_sheet_id,
            Evaluation.is_current.is_(True),
        )
    ).all()
    return {row.question_id: row for row in rows}


def _effective_marks(evaluation: Evaluation) -> Optional[float]:
    """Marks that count, honouring any teacher adjustment.

    A teacher override is stored as its own evaluation row, so the current row
    already carries the authoritative figure. Per-criterion teacher edits are
    summed when present.
    """
    if evaluation.status in (
        EvaluationStatus.FAILED.value,
        EvaluationStatus.REJECTED.value,
        EvaluationStatus.PENDING.value,
        EvaluationStatus.RUNNING.value,
    ):
        return None
    components = evaluation.score_components or []
    if components and any(c.teacher_awarded_marks is not None for c in components):
        return round(
            sum(
                (c.teacher_awarded_marks if c.teacher_awarded_marks is not None
                 else c.awarded_marks)
                for c in components
            ),
            2,
        )
    return round(evaluation.awarded_marks, 2)


def compute_sheet_totals(db: Session, answer_sheet: AnswerSheet) -> SheetTotals:
    """Total one answer sheet, applying optional-question selection."""
    questions: Sequence[Question] = db.scalars(
        select(Question)
        .where(
            Question.examination_id == answer_sheet.examination_id,
            Question.parent_question_id.is_(None),
        )
        .order_by(Question.display_order)
    ).all()

    answers = {
        a.question_id: a
        for a in db.scalars(
            select(StudentAnswer).where(
                StudentAnswer.answer_sheet_id == answer_sheet.id
            )
        ).all()
    }
    evaluations = current_evaluations(db, answer_sheet.id)

    scores: List[QuestionScore] = []
    warnings: List[str] = []

    for question in questions:
        answer = answers.get(question.id)
        evaluation = evaluations.get(question.id)
        marks = _effective_marks(evaluation) if evaluation else None
        scores.append(
            QuestionScore(
                question_id=question.id,
                question_number=question.question_number,
                maximum_marks=question.maximum_marks,
                awarded_marks=marks,
                counts_toward_total=True,
                is_evaluated=marks is not None,
                needs_review=bool(evaluation and evaluation.manual_review_required),
                option_group=question.option_group,
            )
        )
        if answer is None:
            warnings.append(
                f"question {question.question_number}: no answer record exists"
            )

    _apply_option_groups(questions, scores, warnings)

    counted = [s for s in scores if s.counts_toward_total]
    total_awarded = round(
        sum(s.awarded_marks or 0.0 for s in counted), 2
    )
    total_maximum = round(sum(s.maximum_marks for s in counted), 2)
    percentage = round((total_awarded / total_maximum) * 100, 2) if total_maximum else 0.0

    return SheetTotals(
        total_awarded=total_awarded,
        total_maximum=total_maximum,
        percentage=percentage,
        counted_questions=len(counted),
        evaluated_questions=sum(1 for s in scores if s.is_evaluated),
        total_questions=len(scores),
        pending_questions=sum(
            1 for s in counted if not s.is_evaluated
        ),
        needs_review_questions=sum(1 for s in scores if s.needs_review),
        question_scores=scores,
        warnings=warnings,
    )


def _apply_option_groups(
    questions: Sequence[Question],
    scores: List[QuestionScore],
    warnings: List[str],
) -> None:
    """Keep the best N attempts in each option group; exclude the rest."""
    by_id = {q.id: q for q in questions}
    groups: Dict[str, List[QuestionScore]] = {}
    for score in scores:
        question = by_id.get(score.question_id)
        if question is None or not question.is_optional or not question.option_group:
            continue
        groups.setdefault(question.option_group, []).append(score)

    for group_name, members in groups.items():
        question = by_id[members[0].question_id]
        choose = question.choose_count or 1
        if choose >= len(members):
            continue

        attempted = [m for m in members if m.awarded_marks is not None]
        if len(attempted) <= choose:
            # Not enough graded attempts to choose from yet; exclude only the
            # clearly unattempted ones so the pending count stays honest.
            for member in members:
                if member.awarded_marks is None and len(attempted) >= choose:
                    member.counts_toward_total = False
                    member.excluded_reason = (
                        f"not among the best {choose} in option group {group_name}"
                    )
            continue

        ranked = sorted(attempted, key=lambda m: m.awarded_marks or 0.0, reverse=True)
        keep = {id(m) for m in ranked[:choose]}
        for member in members:
            if id(member) not in keep:
                member.counts_toward_total = False
                member.excluded_reason = (
                    f"best {choose} of {len(members)} counted in option group "
                    f"{group_name}"
                )
        warnings.append(
            f"option group {group_name}: counted the best {choose} of "
            f"{len(attempted)} attempted questions"
        )


def refresh_sheet_total(db: Session, answer_sheet: AnswerSheet) -> SheetTotals:
    """Recompute and store the sheet total, advancing its status."""
    totals = compute_sheet_totals(db, answer_sheet)
    answer_sheet.total_awarded_marks = totals.total_awarded
    progress = dict(answer_sheet.progress or {})
    progress.update(
        {
            "evaluated_questions": totals.evaluated_questions,
            "total_questions": totals.total_questions,
            "pending_questions": totals.pending_questions,
            "needs_review_questions": totals.needs_review_questions,
            "percentage": totals.percentage,
        }
    )
    answer_sheet.progress = progress

    if answer_sheet.status in (
        SheetStatus.EVALUATING.value, SheetStatus.SEGMENTED.value,
    ) and totals.is_complete:
        answer_sheet.status = (
            SheetStatus.UNDER_REVIEW.value if totals.needs_review_questions
            else SheetStatus.EVALUATED.value
        )
    db.flush()
    return totals


def validate_question_marks(
    questions: Sequence[Question], examination_maximum: float
) -> Tuple[bool, List[str]]:
    """Check question marks against the examination maximum (Phase 3).

    Optional questions make the plain sum misleading: six 10-mark questions of
    which four count is a 40-mark paper, not a 60-mark one. The countable total
    is computed per option group.
    """
    errors: List[str] = []
    top_level = [q for q in questions if q.parent_question_id is None]
    if not top_level:
        return False, ["The examination has no questions configured."]

    countable = 0.0
    groups: Dict[str, List[Question]] = {}
    for question in top_level:
        if question.is_optional and question.option_group:
            groups.setdefault(question.option_group, []).append(question)
        else:
            countable += question.maximum_marks

    for name, members in groups.items():
        choose = members[0].choose_count or 1
        if choose > len(members):
            errors.append(
                f"option group {name}: choose_count is {choose} but the group "
                f"only has {len(members)} questions"
            )
            choose = len(members)
        if len({m.choose_count or 1 for m in members}) > 1:
            errors.append(
                f"option group {name}: members disagree on choose_count; every "
                f"question in a group must specify the same value"
            )
        best = sorted((m.maximum_marks for m in members), reverse=True)[:choose]
        countable += sum(best)

    for question in top_level:
        if question.maximum_marks <= 0:
            errors.append(
                f"question {question.question_number} has no mark allocation"
            )
        children = [q for q in questions if q.parent_question_id == question.id]
        if children:
            child_total = sum(c.maximum_marks for c in children)
            if child_total > 0 and abs(child_total - question.maximum_marks) > 0.011:
                errors.append(
                    f"question {question.question_number}: sub-questions total "
                    f"{child_total} but the question is worth "
                    f"{question.maximum_marks}"
                )

    if abs(countable - examination_maximum) > 0.011:
        errors.append(
            f"countable question marks total {countable} but the examination "
            f"maximum is {examination_maximum}"
            + (
                " (optional groups counted at their best-N allocation)"
                if groups else ""
            )
        )

    return not errors, errors
