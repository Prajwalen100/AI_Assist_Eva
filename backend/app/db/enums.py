"""Domain enumerations.

Stored as strings so they are readable in the database and so adding a value
does not require an ``ALTER TYPE`` on a live table.
"""
from __future__ import annotations

from enum import Enum


class StrEnum(str, Enum):
    """str-valued enum (``enum.StrEnum`` is 3.11+; this keeps 3.9 support)."""

    def __str__(self) -> str:
        return str(self.value)


class UserRole(StrEnum):
    """The only role that can sign in.

    This platform is for teaching staff. There is one kind of account -
    a teacher (professor) - and it can do everything: set up papers, upload
    and process answer sheets, review and override marks, finalise results,
    manage students and departments, and configure the AI and OCR providers.

    There is deliberately no privilege ladder. A single-role system where
    every account is trusted equally is honest about what it is; a ladder
    with one rung on it would only invite someone to assume the other rungs
    still mean something.

    Accounts created before the platform became teaching-staff-only may still
    hold other role strings in the database. Those rows are kept (nothing is
    deleted) but they cannot sign in: see ``is_sign_in_role`` below and
    migration 0011.
    """

    TEACHER = "teacher"


#: Role strings that may exist in ``users.role`` on a database created before
#: the platform became teaching-staff-only. They are refused at sign-in.
LEGACY_ROLES = frozenset(
    {"super_admin", "college_admin", "exam_coordinator", "student"}
)


def is_sign_in_role(role: str) -> bool:
    """Whether an account with this stored role may sign in."""
    return role == UserRole.TEACHER.value


class QuestionType(StrEnum):
    SHORT_ANSWER = "short_answer"
    LONG_ANSWER = "long_answer"
    DESCRIPTIVE = "descriptive"
    SUBQUESTION_GROUP = "subquestion_group"
    OPTIONAL = "optional"


class ExamStatus(StrEnum):
    DRAFT = "draft"                    # being configured
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"              # accepting answer sheets
    EVALUATING = "evaluating"
    REVIEW = "review"                  # awaiting teacher sign-off
    PUBLISHED = "published"
    ARCHIVED = "archived"


class DocumentKind(StrEnum):
    QUESTION_PAPER = "question_paper"
    ANSWER_KEY = "answer_key"
    MARKING_SCHEME = "marking_scheme"
    SUPPLEMENTARY = "supplementary"


class SheetStatus(StrEnum):
    UPLOADED = "uploaded"
    QUEUED = "queued"
    CONVERTING = "converting"
    PREPROCESSING = "preprocessing"
    OCR_RUNNING = "ocr_running"
    OCR_REVIEW = "ocr_review"          # awaiting human OCR correction
    SEGMENTED = "segmented"
    EVALUATING = "evaluating"
    EVALUATED = "evaluated"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"              # teacher signed off
    PUBLISHED = "published"
    FAILED = "failed"


class OCRStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    LOW_CONFIDENCE = "low_confidence"
    MANUALLY_CORRECTED = "manually_corrected"
    ILLEGIBLE = "illegible"
    NOT_CONFIGURED = "not_configured"  # no provider credentials - never faked
    FAILED = "failed"


class EvaluationStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    NEEDS_MANUAL_REVIEW = "needs_manual_review"
    QC_FLAGGED = "qc_flagged"
    REJECTED = "rejected"              # invalid model response
    SUPERSEDED = "superseded"          # replaced by a re-evaluation
    FAILED = "failed"


class EvaluationSource(StrEnum):
    AI_PRIMARY = "ai_primary"
    AI_QUALITY_CHECK = "ai_quality_check"
    TEACHER_OVERRIDE = "teacher_override"


class ReviewDecision(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    MARKS_MODIFIED = "marks_modified"
    REEVALUATION_REQUESTED = "reevaluation_requested"
    OCR_CORRECTED = "ocr_corrected"
    REJECTED = "rejected"


class ReviewActionType(StrEnum):
    VIEWED = "viewed"
    COMMENT_ADDED = "comment_added"
    MARKS_CHANGED = "marks_changed"
    OCR_CORRECTED = "ocr_corrected"
    REEVALUATION_REQUESTED = "reevaluation_requested"
    APPROVED = "approved"
    REJECTED = "rejected"
    PUBLISHED = "published"


class JobType(StrEnum):
    PDF_CONVERSION = "pdf_conversion"
    IMAGE_PREPROCESS = "image_preprocess"
    OCR = "ocr"
    SEGMENTATION = "segmentation"
    EVALUATION = "evaluation"
    QUALITY_CHECK = "quality_check"
    SCORE_AGGREGATION = "score_aggregation"
    REPORT_GENERATION = "report_generation"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    RETRYING = "retrying"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    SKIPPED = "skipped"


class AIOperation(StrEnum):
    EVALUATION = "evaluation"
    QUALITY_CHECK = "quality_check"
    OCR_VISION = "ocr_vision"
    QUESTION_EXTRACTION = "question_extraction"
