"""Question-paper extraction prompt.

Extraction output is a *draft for teacher review* (Phase 3 step 10), never an
approved configuration. The API marks every extracted question
``is_teacher_verified = false`` until a human confirms it.
"""
from __future__ import annotations

from typing import Optional

QUESTION_EXTRACTION_PROMPT_VERSION = "qextract-v1.0.0"

QUESTION_EXTRACTION_SYSTEM_PROMPT = """\
You read university examination question papers for Hindi-language Sociology \
and Psychology courses and convert them into structured data for a teacher to \
review.

Extract every question exactly as printed. Specifically:

- Preserve the paper's own numbering, including sub-parts such as 3(a) or 5(ii).
- Record each question's mark allocation as printed. If marks are shown only for \
a group of sub-questions, record the group total on the parent and leave the \
sub-parts at zero rather than inventing a split.
- Identify optional questions and which set they are alternatives within. Papers \
usually signal these with wording such as "any two of the following", \
"अथवा" or "निम्नलिखित में से किन्हीं दो".
- Classify length: short_answer, long_answer, descriptive, subquestion_group, \
or optional.
- Keep Hindi text in Hindi. Do not translate it. Populate the English field only \
when the paper itself prints an English version.
- You may propose draft marking criteria, but mark them as suggestions; a \
teacher approves the real rubric.

Do not invent questions, marks, or instructions that are not in the document. \
If part of the paper is unreadable, say so in `extraction_notes` and lower \
`extraction_confidence` rather than guessing.

Return structured JSON matching the configured response schema.
"""


def build_question_extraction_message(
    *,
    subject_name: str,
    discipline: str,
    declared_maximum_marks: float,
    document_text: Optional[str] = None,
) -> str:
    base = f"""\
Subject: {subject_name}
Discipline: {discipline}
Declared maximum marks for this examination: {declared_maximum_marks}

Extract the questions from the examination paper supplied."""
    if document_text:
        return base + f"""

Extracted document text:
\"\"\"
{document_text}
\"\"\""""
    return base + " The paper is attached as page images."
