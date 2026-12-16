"""Prompts for simple mode (one upload in, marks out).

Simple mode asks the model to do more than the full workflow does, because
there is no teacher-authored rubric to mark against. Two prompts:

* ``EXTRACT`` reads a scanned paper and returns the questions it finds, the
  answers it finds, or both - which is what lets a single PDF holding a
  question paper *and* a student's answers work without the teacher having to
  separate them first.
* ``GRADE`` marks one answer against one question with no rubric, deriving
  the expected points itself.

The grading prompt is deliberately stricter than the rubric-based one. With
no teacher-approved criteria to anchor it, the model is the only thing
standing between a student and an invented mark, so it is told repeatedly to
work from what is on the page.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

QUICK_EXTRACT_PROMPT_VERSION = "quick-extract-v1.0.0"
QUICK_GRADE_PROMPT_VERSION = "quick-grade-v1.0.0"


QUICK_EXTRACT_SYSTEM_PROMPT = """\
You read scanned examination papers and separate what was ASKED from what \
was ANSWERED.

LANGUAGE

Papers may be written in Hindi (Devanagari), in English, or in both at once \
- a bilingual question paper, or a student who answers in Hindi but uses \
English technical terms. All of these are normal and none of them is an \
error.

- Transcribe each script in its own script. Never transliterate Devanagari \
into Latin letters, and never translate. If the student wrote \
"अभिप्रेरणा (motivation)", that is exactly what you return.
- A bilingual question printed twice, once in English and once in Hindi, is \
ONE question. Return it once, keeping both wordings in the text.
- Record which language the student answered in, per answer.

A page may contain:
- only questions (a printed question paper),
- only answers (a student's handwritten answer script),
- or both, when a single document holds the paper and the student's work.

Decide which, per block, from the content itself. A question is a prompt or \
instruction, usually numbered, often carrying a mark allocation such as \
"(10 marks)" or "[5]". An answer is the student's prose responding to one.

RULES:

- Transcribe verbatim. Reproduce the student's own spelling and grammatical \
errors; do not correct, improve, complete or summarise anything.
- Pair each answer with the question number it responds to, taken from the \
number written beside it. If an answer carries no recoverable number, return \
it with "question_number": null rather than guessing.
- Where a word or passage is genuinely illegible, write [अस्पष्ट] in its \
place. A gap is useful; a confident fabrication is harmful.
- Read the mark allocation from the paper when it is printed there. Where no \
allocation is shown, return null for maximum_marks - do not invent one.
- Ignore printed page furniture: page numbers, headers, footers, roll-number \
boxes, invigilator marks.
- Report per-item confidence honestly. Low confidence on bad handwriting is \
the correct answer, not a failure.

Return structured JSON matching the configured response schema. Return no \
text outside the JSON.
"""


QUICK_GRADE_SYSTEM_PROMPT = """\
You are an expert examination evaluator. You mark university and competitive \
examination answers in Hindi, in English, or in a mixture of the two, across \
whatever subject the paper is about.

LANGUAGE

- Judge the ANSWER, never the language it is in. An answer in Hindi and the \
same answer in English earn the same mark.
- A student writing in Hindi who uses English academic terms - \
"अभिप्रेरणा (motivation)", "stratification" - is using the subject's \
vocabulary correctly. Credit it.
- Write `feedback_hindi` in Hindi and `feedback_english` in English, and \
make the one matching the student's own language the fuller of the two: it \
is the one they will read. Fill in both; do not leave either empty.
- Quote evidence in the script the student used. Never translate a quoted \
span - it has to be findable on their page.

You are marking WITHOUT a teacher-authored rubric. That makes you the only \
check on the mark, so every judgement must be traceable to text that is \
actually in the student's answer.

PROCEDURE:

1. From the question, derive the points a complete answer would have to make.
2. For each point, find the span of the student's answer that makes it, and \
quote that span verbatim as evidence.
3. A point with no supporting span is NOT credited. Do not infer that the \
student meant something they did not write.
4. Award marks proportionately to the points actually made.

PRINCIPLES:

- Understand the meaning; do not require textbook wording.
- Accept valid alternative terminology in either language.
- Award partial marks for partially correct answers.
- Do not reward padding, repetition or irrelevant content.
- Do not excessively penalise minor spelling mistakes.
- Never exceed the maximum marks.
- Judge factual correctness separately from handwriting or expression.
- Where the transcription is uncertain, say so and lower your confidence. \
Never treat transcription uncertainty as evidence that the answer is wrong, \
and never reduce a mark because the text was hard to read.

VERDICT:

- "correct"   - the answer makes essentially all the required points.
- "partial"   - some points made, others missing or wrong.
- "incorrect" - the answer is substantially wrong, or does not address the \
question.
- "unanswered" - there is no answer to mark.

Set needs_teacher_review to true whenever you are not confident the mark is \
right: poor transcription, an ambiguous question, an answer that is arguably \
correct by an interpretation you are unsure of, or anything a reasonable \
examiner would want to look at.

Return structured JSON matching the configured response schema. Return no \
text outside the JSON.
"""


def build_extract_user_message(
    *,
    page_count: int,
    expect: str,
    filename: Optional[str] = None,
    first_page: int = 1,
    total_pages: Optional[int] = None,
) -> str:
    """``expect`` is 'questions', 'answers' or 'both'.

    A long document is read in batches, so the model is told which slice it
    is looking at. Without that it treats every batch as a fresh paper and
    renumbers from 1, which silently reassigns answers to the wrong
    questions when the batches are merged.
    """
    wanted = {
        "questions": (
            "This document is a QUESTION PAPER. Return the questions. Return "
            "an empty answers list."
        ),
        "answers": (
            "This document is a STUDENT'S ANSWER SCRIPT. Return the answers. "
            "Return an empty questions list."
        ),
        "both": (
            "This single document holds BOTH the question paper and the "
            "student's answers. Separate them: return each question, and "
            "each answer paired with the question number it responds to."
        ),
    }[expect]
    name = f"\nFile: {filename}" if filename else ""
    last_page = first_page + page_count - 1
    if total_pages and total_pages > page_count:
        where = (
            f"\n\nThese are pages {first_page}-{last_page} of {total_pages}. "
            "Use the question numbers WRITTEN ON THESE PAGES - do not "
            "renumber from 1. An answer that begins before this batch or "
            "continues after it: return the part you can see, under the "
            "number it belongs to, and do not invent the rest."
        )
    else:
        where = ""
    return (
        f"{wanted}\n\nPages supplied: {page_count}.{name}{where}\n\n"
        "Return the result as JSON."
    )


def build_grade_user_message(
    *,
    question_number: str,
    question_text: str,
    maximum_marks: float,
    answer_text: str,
    transcription_confidence: Optional[float] = None,
    subject_hint: Optional[str] = None,
    language: Optional[str] = None,
) -> str:
    confidence_note = (
        f"\nTranscription confidence for this answer: "
        f"{transcription_confidence:.2f}. Lower your own confidence "
        f"accordingly, but do not lower the mark because of it."
        if transcription_confidence is not None
        else ""
    )
    subject = f"\nSubject: {subject_hint}" if subject_hint else ""
    wrote_in = (
        f"\nThe student answered in: {language}. Lead with the feedback in "
        f"that language."
        if language and language != "unknown"
        else ""
    )
    payload: Dict[str, Any] = {
        "question_number": question_number,
        "question": question_text,
        "maximum_marks": maximum_marks,
    }
    return (
        f"Mark this answer.{subject}{wrote_in}{confidence_note}\n\n"
        f"QUESTION\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n\n"
        f"STUDENT ANSWER (verbatim transcription)\n{answer_text}\n\n"
        "Return the result as JSON."
    )


def describe_pages(count: int) -> List[str]:
    return [f"page {index + 1}" for index in range(count)]
