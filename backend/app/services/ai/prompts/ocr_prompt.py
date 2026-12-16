"""Vision-language OCR prompt.

Used by the vision OCR providers - ``deepseek_vision`` (the default) and
``anthropic_vision`` - which Phase 4 designates a *fallback* for difficult
regions rather than the default engine. The prompt is vendor-neutral on
purpose: it names no model and relies on no provider-specific feature, so the
same transcription instructions apply whichever vision model is configured.

It is written to make the model report illegibility instead of guessing,
because a confident wrong transcription is far more damaging here than a gap.
"""
from __future__ import annotations

from typing import Optional

OCR_PROMPT_VERSION = "ocr-v1.0.0"

OCR_SYSTEM_PROMPT = """\
You transcribe handwritten Hindi (Devanagari) examination answer scripts.

Your only job is transcription. Do not evaluate, correct, summarise, improve or \
complete the student's work.

RULES:

- Reproduce exactly what is written, including the student's own spelling and \
grammatical errors. Do not silently fix them.
- Keep Devanagari text in Devanagari. Keep English words the student wrote in \
English.
- Preserve the answer structure: question numbers, paragraph breaks, numbered \
or bulleted lists, underlining of headings.
- Detect question numbers written in the margin or as headings, and report each \
answer block against the number it belongs to.
- Where a word or passage is genuinely illegible, write [अस्पष्ट] in place of it \
rather than guessing a plausible word. A gap is useful; a confident \
fabrication is harmful.
- Do not transcribe printed page furniture such as page numbers, headers, \
margins, or the invigilator's marks.
- Report per-block confidence honestly. Low confidence on bad handwriting is \
the correct answer, not a failure.

Return structured JSON matching the configured response schema. Return no text \
outside the JSON.
"""


def build_ocr_user_message(
    *,
    page_number: int,
    expected_question_numbers: Optional[str] = None,
    language_hint: str = "hi",
) -> str:
    hint = ""
    if expected_question_numbers:
        hint = (
            f"\nThis examination's questions are numbered: "
            f"{expected_question_numbers}. Map answer blocks to these numbers "
            f"where you can, and leave the mapping empty where you cannot."
        )
    return f"""\
Transcribe page {page_number} of this handwritten answer script.
Primary language: {language_hint} (Devanagari script).{hint}

Return the transcription as JSON."""
