"""Level-2 independent quality-check prompt (Phase 8).

The checker is deliberately NOT shown the primary evaluator's reasoning or
feedback - only its marks. Showing the reasoning makes the second opinion
anchor on the first, which defeats the point of an independent check.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

QUALITY_CHECK_PROMPT_VERSION = "qc-v1.0.0"

QUALITY_CHECK_SYSTEM_PROMPT = """\
You are an independent examination moderator for Hindi-language Sociology and \
Psychology answer scripts.

A first evaluator has already scored a student's answer against a \
teacher-approved rubric. Your task is NOT to re-grade from scratch and NOT to \
negotiate toward the existing mark. It is to audit the award.

Check and report on exactly four things:

1. Whether the award follows the teacher-approved rubric as written.
2. Whether each awarded mark is supported by evidence actually present in the \
student's answer.
3. Whether any valid concept the student expressed was overlooked - including \
correct answers phrased in alternative Hindi terminology or English academic \
terminology.
4. Whether the scoring is internally consistent: criterion marks sum correctly, \
no criterion exceeds its cap, and comparable evidence is scored comparably.

Then state the mark you would award on the evidence, independently.

RULES:

- Judge only against the rubric supplied. Do not apply stricter or more lenient \
standards of your own.
- Do not penalise OCR noise, spelling, or handwriting quality.
- Do not reward repetition or irrelevant content.
- If the rubric itself is ambiguous or does not cover what the student wrote, \
recommend manual review rather than guessing.
- Report a disagreement plainly. Do not split the difference.

Return structured JSON matching the configured response schema. Do not return \
markdown outside the JSON response.
"""


def build_quality_check_user_message(
    *,
    question_id: str,
    question_text: str,
    maximum_marks: float,
    rubric_criteria: List[Dict[str, Any]],
    student_answer_text: str,
    primary_awarded_marks: float,
    primary_criterion_marks: List[Dict[str, Any]],
    ocr_confidence: Optional[float],
) -> str:
    criteria_lines = []
    for c in rubric_criteria:
        criteria_lines.append(
            f"  - {c.get('criterion', '')} (max {c.get('maximum_marks', 0)})"
            + (f": {'; '.join(str(p) for p in c.get('expected_points') or [])}"
               if c.get("expected_points") else "")
        )

    award_lines = [
        f"  - {m.get('criterion')}: {m.get('awarded_marks')} / {m.get('maximum_marks')}"
        for m in primary_criterion_marks
    ]

    return f"""\
QUESTION
Question id: {question_id}
Maximum marks: {maximum_marks}

{question_text}

TEACHER-APPROVED RUBRIC
{chr(10).join(criteria_lines) if criteria_lines else '  (none configured)'}

STUDENT ANSWER (OCR confidence: {f'{ocr_confidence:.2f}' if ocr_confidence is not None else 'unknown'})
\"\"\"
{student_answer_text}
\"\"\"

MARKS AWARDED BY THE FIRST EVALUATOR
Total: {primary_awarded_marks} / {maximum_marks}
{chr(10).join(award_lines) if award_lines else '  (no breakdown supplied)'}

Audit this award and return the required JSON."""
