"""Learning from the teacher's own corrections.

WHAT THIS IS, AND WHAT IT IS NOT

    This does not fine-tune anything. No weights change, and the provider
    offers no training API. Saying otherwise would be a lie that showed up
    the first time somebody checked.

    What it does is narrower and real: every time a teacher changes a mark,
    that is a labelled example of this examiner's standard. Those examples
    are summarised and put in front of the model on the next paper, so it
    marks the way this teacher marks rather than the way a generic examiner
    might. In-context learning, from data the platform already records.

WHY THE DATA IS ALREADY HERE

    Amending a mark never overwrites: it writes a new Evaluation with
    `source = teacher_override` and `supersedes_id` pointing at the AI's
    row. Every correction is therefore a (what the AI said, what the teacher
    said) pair, with the question attached. No new table, no migration.

WHY IT MEASURES ITSELF

    A feedback loop that cannot be checked is a feedback loop that quietly
    makes things worse. `accuracy_trend` compares the error on the oldest
    corrections against the newest, so the claim "it is getting closer" is
    something the screen reports rather than something this docstring
    asserts. If the number does not move, it says so.
"""
from __future__ import annotations

import statistics
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.enums import EvaluationSource
from app.db.models import Evaluation, Question, StudentAnswer

logger = get_logger(__name__)

#: Corrections shown to the model as worked examples. Enough to convey a
#: standard, few enough to leave the prompt about the answer being marked.
EXAMPLES_IN_PROMPT = 6

#: Below this there is no pattern, only noise. Two corrections on two
#: questions say nothing about an examiner's standard, and feeding them back
#: would make the model chase coincidences.
MIN_CORRECTIONS = 4

#: A correction smaller than this is rounding, not disagreement.
MATERIAL_DIFFERENCE = 0.5


@dataclass
class Correction:
    question_text: str
    answer_excerpt: str
    ai_marks: float
    teacher_marks: float
    maximum_marks: float

    @property
    def delta(self) -> float:
        """Positive means the AI was generous, negative means harsh."""
        return self.ai_marks - self.teacher_marks

    @property
    def normalised_delta(self) -> float:
        """Delta as a fraction of the question, so 10s and 2s compare."""
        return self.delta / self.maximum_marks if self.maximum_marks else 0.0


def recent_corrections(
    db: Session,
    college_id: Optional[uuid.UUID],
    *,
    limit: int = 60,
) -> List[Correction]:
    """Teacher amendments, newest first, paired with what the AI proposed."""
    overrides = db.scalars(
        select(Evaluation)
        .where(
            Evaluation.college_id == college_id,
            Evaluation.source == EvaluationSource.TEACHER_OVERRIDE.value,
            Evaluation.supersedes_id.is_not(None),
        )
        .order_by(Evaluation.created_at.desc())
        .limit(limit)
    ).all()

    corrections: List[Correction] = []
    for override in overrides:
        original = db.get(Evaluation, override.supersedes_id)
        if original is None or original.awarded_marks is None:
            continue
        if abs(original.awarded_marks - (override.awarded_marks or 0)) < (
            MATERIAL_DIFFERENCE
        ):
            continue

        question = db.get(Question, override.question_id)
        if question is None:
            continue
        answer = db.get(StudentAnswer, override.student_answer_id)
        excerpt = (
            (answer.corrected_text or answer.ocr_text or "") if answer else ""
        ).strip()

        corrections.append(
            Correction(
                question_text=question.question_text or "",
                answer_excerpt=excerpt[:400],
                ai_marks=float(original.awarded_marks),
                teacher_marks=float(override.awarded_marks or 0),
                maximum_marks=float(question.maximum_marks or 0),
            )
        )
    return corrections


def accuracy_trend(corrections: List[Correction]) -> Dict[str, Any]:
    """Is the gap between the AI and this teacher actually narrowing?

    Compares the oldest half of corrections against the newest half. Both
    halves are the teacher's own marking, so this measures the AI moving
    toward them rather than any change in the papers.

    Reported as a measurement, including when it is unflattering: a loop
    that only ever reports improvement is not a measurement.
    """
    if len(corrections) < MIN_CORRECTIONS * 2:
        return {
            "measurable": False,
            "corrections": len(corrections),
            "note": (
                f"Needs about {MIN_CORRECTIONS * 2} corrections before a "
                f"trend means anything."
            ),
        }

    # `recent_corrections` returns newest first.
    newest = corrections[: len(corrections) // 2]
    oldest = corrections[len(corrections) // 2 :]

    def mae(group: List[Correction]) -> float:
        return statistics.fmean(abs(c.normalised_delta) for c in group)

    before, after = mae(oldest), mae(newest)
    change = before - after
    return {
        "measurable": True,
        "corrections": len(corrections),
        # Expressed per 10 marks, which is how a teacher thinks about it.
        "error_before_per_10": round(before * 10, 2),
        "error_now_per_10": round(after * 10, 2),
        "improved": change > 0.01,
        "note": (
            f"Agreement has improved: the AI is now about "
            f"{round(change * 10, 2)} marks per 10 closer to your marking."
            if change > 0.01
            else "No clear change yet. More corrections will tell."
        ),
    }


def build_calibration_note(
    db: Session, college_id: Optional[uuid.UUID]
) -> Optional[str]:
    """The guidance appended to the grading prompt, or None if too early.

    Two parts, because they teach different things: a single bias figure
    ("you run generous") corrects the overall level, and worked examples
    ("this answer, you gave 8, the teacher gave 5") convey the standard that
    a number cannot.
    """
    corrections = recent_corrections(db, college_id)
    if len(corrections) < MIN_CORRECTIONS:
        return None

    bias = statistics.fmean(c.normalised_delta for c in corrections) * 10
    if bias > 0.3:
        direction = (
            f"You have been running about {abs(round(bias, 1))} marks per 10 "
            f"MORE GENEROUS than this examiner. Award less where a point is "
            f"only partly made."
        )
    elif bias < -0.3:
        direction = (
            f"You have been running about {abs(round(bias, 1))} marks per 10 "
            f"HARSHER than this examiner. Give credit where a point is made "
            f"in the student's own words."
        )
    else:
        direction = (
            "Your overall level matches this examiner closely. Keep it."
        )

    lines = [
        "",
        "CALIBRATION — HOW THIS EXAMINER MARKS",
        "",
        f"Based on {len(corrections)} marks this teacher has corrected.",
        direction,
        "",
        "Worked examples of their standard (your mark -> their mark):",
    ]
    for correction in corrections[:EXAMPLES_IN_PROMPT]:
        excerpt = correction.answer_excerpt[:180].replace("\n", " ")
        lines.append(
            f'- Q: "{correction.question_text[:110]}" '
            f'(out of {correction.maximum_marks:g})\n'
            f'  Answer: "{excerpt}"\n'
            f"  You gave {correction.ai_marks:g}; they gave "
            f"{correction.teacher_marks:g}."
        )
    lines += [
        "",
        "Apply this standard. It is the examiner's judgement, not a hint - "
        "but it does not override the evidence: never credit a point the "
        "answer in front of you does not make.",
    ]
    note = "\n".join(lines)
    logger.info(
        "calibration_applied corrections=%s bias_per_10=%.2f",
        len(corrections), bias,
    )
    return note


def calibration_status(
    db: Session, college_id: Optional[uuid.UUID]
) -> Dict[str, Any]:
    """What the UI shows about the loop."""
    corrections = recent_corrections(db, college_id)
    bias = (
        statistics.fmean(c.normalised_delta for c in corrections) * 10
        if corrections
        else 0.0
    )
    return {
        "corrections": len(corrections),
        "active": len(corrections) >= MIN_CORRECTIONS,
        "needed": max(0, MIN_CORRECTIONS - len(corrections)),
        "bias_per_10": round(bias, 2),
        "trend": accuracy_trend(corrections),
    }
