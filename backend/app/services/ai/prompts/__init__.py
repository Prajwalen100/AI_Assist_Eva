"""Version-controlled prompt templates.

Every evaluation records the ``prompt_version`` it was produced with, so a
change in grading behaviour can always be traced to a prompt change. Editing a
prompt means adding a new version, never mutating a released one - otherwise
``evaluations.prompt_version`` would point at text that no longer exists.
"""
from app.services.ai.prompts.evaluation_prompt import (
    EVALUATION_PROMPT_VERSION,
    EVALUATION_SYSTEM_PROMPT,
    build_evaluation_user_message,
)
from app.services.ai.prompts.quality_check_prompt import (
    QUALITY_CHECK_PROMPT_VERSION,
    QUALITY_CHECK_SYSTEM_PROMPT,
    build_quality_check_user_message,
)
from app.services.ai.prompts.question_extraction_prompt import (
    QUESTION_EXTRACTION_PROMPT_VERSION,
    QUESTION_EXTRACTION_SYSTEM_PROMPT,
    build_question_extraction_message,
)
from app.services.ai.prompts.ocr_prompt import (
    OCR_PROMPT_VERSION,
    OCR_SYSTEM_PROMPT,
    build_ocr_user_message,
)

#: Registry used by the admin screen to show which prompts are live.
PROMPT_REGISTRY = {
    "evaluation": EVALUATION_PROMPT_VERSION,
    "quality_check": QUALITY_CHECK_PROMPT_VERSION,
    "question_extraction": QUESTION_EXTRACTION_PROMPT_VERSION,
    "ocr_vision": OCR_PROMPT_VERSION,
}

__all__ = [
    "PROMPT_REGISTRY",
    "EVALUATION_PROMPT_VERSION", "EVALUATION_SYSTEM_PROMPT", "build_evaluation_user_message",
    "QUALITY_CHECK_PROMPT_VERSION", "QUALITY_CHECK_SYSTEM_PROMPT",
    "build_quality_check_user_message",
    "QUESTION_EXTRACTION_PROMPT_VERSION", "QUESTION_EXTRACTION_SYSTEM_PROMPT",
    "build_question_extraction_message",
    "OCR_PROMPT_VERSION", "OCR_SYSTEM_PROMPT", "build_ocr_user_message",
]
