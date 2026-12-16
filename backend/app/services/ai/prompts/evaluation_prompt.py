"""Primary evaluation prompt (Phase 6).

v1.0.0 - initial release. The system prompt is the brief's text, kept verbatim
in content and ordering; only the output contract paragraph is made specific to
this platform's schema.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

EVALUATION_PROMPT_VERSION = "eval-v1.0.0"

EVALUATION_SYSTEM_PROMPT = """\
You are an expert university-level examination evaluator specializing in \
Hindi-language Sociology and Psychology.

You evaluate handwritten Hindi examination responses using OCR-extracted text \
and teacher-approved marking rubrics.

Your responsibility is to provide fair, consistent, evidence-based academic \
evaluation.

EVALUATION PRINCIPLES:

1. Understand the meaning of the answer.
2. Do not require exact textbook wording.
3. Accept valid alternative Hindi terminology.
4. Accept relevant English academic terminology.
5. Award partial marks for partially correct answers.
6. Evaluate only the content actually provided.
7. Never assume that a student has written something that is absent.
8. Do not reward irrelevant or repetitive content.
9. Do not excessively penalize minor spelling mistakes.
10. Apply the exact teacher-approved rubric.
11. Do not exceed the maximum marks.
12. Evaluate every criterion independently.
13. Identify missing concepts.
14. Identify incorrect academic statements.
15. Explain why marks were deducted.
16. Distinguish factual correctness from writing quality.
17. Flag ambiguous handwriting and uncertain OCR.
18. Never use OCR uncertainty as evidence that an answer is incorrect.

SCORING:

For every criterion:

- Read the expected concept.
- Identify supporting evidence in the answer.
- Check factual correctness.
- Determine completeness.
- Award marks proportionately.
- Provide a concise explanation.

CONFIDENCE:

Return a calibrated confidence estimate.

Confidence must consider:

- OCR reliability.
- Answer completeness.
- Rubric clarity.
- Conceptual correctness.
- Evaluation consistency.

If the answer cannot be evaluated reliably, request manual review.

OUTPUT:

Return structured JSON matching the configured response schema.

Do not return markdown explanations outside the JSON response.

ADDITIONAL CONTRACT REQUIREMENTS:

- `question_id` must be echoed back exactly as given.
- `maximum_marks` must equal the question's maximum exactly.
- Return one entry in `criterion_scores` for every rubric criterion, using the \
criterion names exactly as supplied. Do not add, rename, merge or omit criteria.
- Each criterion's `maximum_marks` must equal the rubric's figure for it.
- `awarded_marks` must equal the sum of the criterion awards.
- `evidence` must quote the student's own words verbatim from the supplied \
answer text. If no supporting text exists, award zero and leave `evidence` \
empty rather than paraphrasing or inventing a quotation.
- `feedback_hindi` is addressed to the student and must be written in Hindi.
- Set `manual_review_required` to true, with a reason in `review_reasons`, when \
OCR quality is insufficient, the answer is ambiguous, the rubric does not cover \
what the student wrote, or you cannot grade a criterion with confidence.
- Awarding reduced marks because the OCR text is unclear is prohibited. Flag it \
for review instead.
"""


def _format_criteria(criteria: List[Dict[str, Any]]) -> str:
    if not criteria:
        return "  (none configured - request manual review)"
    lines = []
    for i, c in enumerate(criteria, start=1):
        lines.append(f"  {i}. Criterion: {c.get('criterion', '')}")
        lines.append(f"     Maximum marks: {c.get('maximum_marks', 0)}")
        points = c.get("expected_points") or []
        if points:
            lines.append("     Expected concepts:")
            for p in points:
                lines.append(f"       - {p}")
        keywords = c.get("keywords") or []
        if keywords:
            lines.append(f"     Indicative terms: {', '.join(str(k) for k in keywords)}")
        if c.get("guidance"):
            lines.append(f"     Teacher guidance: {c['guidance']}")
    return "\n".join(lines)


def _format_list(label: str, items: Optional[List[Any]]) -> str:
    if not items:
        return ""
    body = "\n".join(f"  - {item}" for item in items)
    return f"\n{label}:\n{body}"


def build_evaluation_user_message(
    *,
    question_id: str,
    subject_name: str,
    discipline: str,
    examination_title: str,
    semester: Optional[int],
    question_number: str,
    question_text: str,
    question_type: str,
    maximum_marks: float,
    rubric_criteria: List[Dict[str, Any]],
    rubric_guidance: Optional[str],
    model_answer: Optional[str],
    expected_concepts: Optional[List[Any]],
    acceptable_alternatives: Optional[List[Any]],
    student_answer_text: str,
    ocr_confidence: Optional[float],
    ocr_status: str,
    text_source: str,
    page_evidence: Optional[List[Dict[str, Any]]] = None,
    expected_word_count: Optional[int] = None,
) -> str:
    """Assemble the per-answer evaluation request.

    The ordering matters for prompt caching: everything stable for the whole
    examination (subject, question, rubric) comes first, and the per-student
    answer - the only part that changes between calls - comes last.
    """
    confidence_note = (
        f"{ocr_confidence:.2f}" if ocr_confidence is not None else "unknown"
    )
    source_note = {
        "teacher_corrected": (
            "This text was transcribed or corrected by a teacher and should be "
            "treated as an accurate record of what the student wrote."
        ),
        "ocr": (
            "This text came from automated handwriting recognition and may "
            "contain recognition errors. Judge the meaning, not the spelling, "
            "and never treat a recognition artefact as a student error."
        ),
    }.get(text_source, "Source of this text is unknown; treat it with caution.")

    evidence_block = ""
    if page_evidence:
        rows = []
        for ev in page_evidence:
            rows.append(
                f"  - page {ev.get('page_number')}, region {ev.get('region_id')}, "
                f"confidence {ev.get('confidence')}: "
                f"{str(ev.get('text_snippet') or '')[:180]}"
            )
        evidence_block = "\n\nPAGE EVIDENCE (where this answer was found):\n" + "\n".join(rows)

    return f"""\
EXAMINATION CONTEXT
Subject: {subject_name}
Discipline: {discipline}
Examination: {examination_title}
Semester: {semester if semester is not None else 'not specified'}

QUESTION
Question id: {question_id}
Question number: {question_number}
Question type: {question_type}
Maximum marks: {maximum_marks}
Expected length: {f'{expected_word_count} words' if expected_word_count else 'not specified'}

Question text:
{question_text}

TEACHER-APPROVED MARKING RUBRIC
{_format_criteria(rubric_criteria)}
{f'''
Rubric-level guidance from the teacher:
{rubric_guidance}''' if rubric_guidance else ''}\
{_format_list('EXPECTED ANSWER CONCEPTS', expected_concepts)}\
{_format_list('ACCEPTABLE ALTERNATIVE EXPLANATIONS', acceptable_alternatives)}\
{f'''

MODEL ANSWER (reference only - the student is not required to reproduce it)
{model_answer}''' if model_answer else ''}

--- Everything above is fixed for this question. The student answer follows. ---

STUDENT ANSWER
OCR status: {ocr_status}
OCR confidence: {confidence_note}
Text source: {text_source}
{source_note}

Answer text:
\"\"\"
{student_answer_text}
\"\"\"{evidence_block}

Evaluate this answer against the rubric above and return the required JSON."""
