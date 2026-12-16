"""Answer-sheet, evaluation and review schemas."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ORMModel


class AnswerPageOut(ORMModel):
    id: uuid.UUID
    page_number: int
    width: Optional[int] = None
    height: Optional[int] = None
    rotation_applied: float = 0.0
    ocr_status: str
    ocr_provider: Optional[str] = None
    ocr_model: Optional[str] = None
    ocr_confidence: Optional[float] = None
    ocr_error: Optional[str] = None
    #: Short-lived URL for the ORIGINAL scan, never the preprocessed version.
    image_url: Optional[str] = None
    region_count: int = 0


class AnswerSheetOut(ORMModel):
    id: uuid.UUID
    examination_id: uuid.UUID
    student_id: uuid.UUID
    status: str
    attempt_number: int
    original_file_name: str
    content_type: str
    size_bytes: int
    page_count: int
    total_awarded_marks: Optional[float] = None
    processing_error: Optional[str] = None
    progress: Dict[str, Any] = Field(default_factory=dict)
    approved_at: Optional[datetime] = None
    teacher_remarks: Optional[str] = None
    created_at: datetime
    student_roll_number: Optional[str] = None
    student_name: Optional[str] = None


class ScoreComponentOut(ORMModel):
    criterion: str
    maximum_marks: float
    awarded_marks: float
    teacher_awarded_marks: Optional[float] = None
    evidence: Optional[str] = None
    feedback: Optional[str] = None
    sequence: int = 0


class EvaluationOut(ORMModel):
    id: uuid.UUID
    student_answer_id: uuid.UUID
    question_id: uuid.UUID
    attempt: int
    source: str
    status: str
    is_current: bool
    maximum_marks: float
    awarded_marks: float
    strengths: List[Any] = Field(default_factory=list)
    missing_concepts: List[Any] = Field(default_factory=list)
    incorrect_concepts: List[Any] = Field(default_factory=list)
    feedback_hindi: Optional[str] = None
    feedback_english: Optional[str] = None
    evaluation_confidence: Optional[float] = None
    manual_review_required: bool = False
    review_reasons: List[Any] = Field(default_factory=list)
    model_id: Optional[str] = None
    prompt_version: Optional[str] = None
    rubric_version: Optional[int] = None
    qc_performed: bool = False
    qc_agrees: Optional[bool] = None
    qc_mark_delta: Optional[float] = None
    qc_notes: Optional[str] = None
    validation_errors: List[Any] = Field(default_factory=list)
    score_components: List[ScoreComponentOut] = Field(default_factory=list)
    created_at: datetime


class EvidenceOut(BaseModel):
    """A link from feedback back to the exact scanned region it came from."""

    answer_page_id: str
    page_number: Optional[int] = None
    region_id: Optional[str] = None
    text_snippet: Optional[str] = None
    bbox: Optional[Dict[str, float]] = None
    confidence: Optional[float] = None


class ReviewItemOut(BaseModel):
    """One row of the side-by-side review screen."""

    student_answer_id: str
    question_id: str
    question_number: str
    question_text: str
    question_text_hindi: Optional[str] = None
    maximum_marks: float
    question_type: str
    is_optional: bool = False

    ocr_status: str
    ocr_text: Optional[str] = None
    ocr_confidence: Optional[float] = None
    corrected_text: Optional[str] = None
    effective_text: Optional[str] = None
    text_source: str = "ocr"
    is_illegible: bool = False
    mapping_confirmed: bool = False
    word_count: Optional[int] = None
    correction_note: Optional[str] = None

    evaluation: Optional[EvaluationOut] = None
    rubric_criteria: List[Dict[str, Any]] = Field(default_factory=list)
    evidence: List[EvidenceOut] = Field(default_factory=list)


class SheetReviewOut(BaseModel):
    answer_sheet: AnswerSheetOut
    examination_title: str
    subject_name: str
    maximum_marks: float
    pages: List[AnswerPageOut]
    items: List[ReviewItemOut]
    totals: Dict[str, Any]
    results_published: bool = False


class MarksUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    awarded_marks: Optional[float] = Field(default=None, ge=0)
    #: criterion name -> marks. Takes precedence over awarded_marks.
    criterion_marks: Optional[Dict[str, float]] = None
    comment: Optional[str] = Field(default=None, max_length=4000)
    #: Feedback for the student, written by the teacher. Used when entering
    #: marks for an answer the AI never evaluated and so produced no feedback.
    feedback_hindi: Optional[str] = Field(default=None, max_length=4000)


class SheetApprovalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    remarks: Optional[str] = Field(default=None, max_length=4000)


class PublishIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notes: Optional[str] = Field(default=None, max_length=2000)
    #: Guard against publishing a partially-reviewed examination by accident.
    confirm_all_approved: bool = True


class UploadResultItem(BaseModel):
    filename: str
    status: str
    answer_sheet_id: Optional[str] = None
    student_roll_number: Optional[str] = None
    error_code: Optional[str] = None
    message: Optional[str] = None


class BulkUploadOut(BaseModel):
    uploaded: int
    rejected: int
    items: List[UploadResultItem]
    job_ids: List[str] = Field(default_factory=list)
