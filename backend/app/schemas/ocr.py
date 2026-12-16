"""Schemas for OCR provider output and the OCR review workflow."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class VisionTextBlock(BaseModel):
    """One transcribed block as returned by a vision-language OCR provider."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(default="", max_length=20000)
    #: Question number the provider believes this block belongs to, if any.
    question_number: str = Field(default="", max_length=32)
    #: The provider's own confidence for this block, 0-1.
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    is_illegible: bool = False
    kind: str = Field(default="answer_text", max_length=32)


class VisionOCRResponse(BaseModel):
    """Structured-output contract for vision-model transcription."""

    model_config = ConfigDict(extra="forbid")

    blocks: List[VisionTextBlock] = Field(default_factory=list)
    full_text: str = Field(default="", max_length=60000)
    page_confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    #: Set when the page holds no student writing at all - a genuinely blank
    #: page, as distinct from a page the provider could not read.
    is_blank: bool = False
    transcription_notes: str = Field(default="", max_length=2000)


class OCRRegionOut(BaseModel):
    """A region as served to the OCR review UI."""

    id: str
    text: str
    confidence: Optional[float] = None
    bbox: Optional[Dict[str, float]] = None
    kind: str = "answer_text"
    detected_question_number: Optional[str] = None
    is_illegible: bool = False


class OCRResultOut(BaseModel):
    """OCR state of one student answer, for the correction screen."""

    student_answer_id: str
    question_id: str
    question_number: str
    question_text: str
    ocr_status: str
    ocr_text: Optional[str] = None
    ocr_confidence: Optional[float] = None
    corrected_text: Optional[str] = None
    corrected_at: Optional[str] = None
    corrected_by_name: Optional[str] = None
    correction_note: Optional[str] = None
    is_illegible: bool = False
    mapping_confirmed: bool = False
    mapping_confidence: Optional[float] = None
    word_count: Optional[int] = None
    #: The text that would actually be evaluated right now.
    effective_text: Optional[str] = None
    text_source: str = "ocr"
    evidence: List[Dict[str, Any]] = Field(default_factory=list)
    provider: Optional[str] = None
    provider_model: Optional[str] = None
    error_message: Optional[str] = None


class OCRCorrectionIn(BaseModel):
    """Teacher correction payload. The original OCR text is never overwritten."""

    model_config = ConfigDict(extra="forbid")

    corrected_text: Optional[str] = Field(default=None, max_length=60000)
    is_illegible: Optional[bool] = None
    mapping_confirmed: Optional[bool] = None
    correction_note: Optional[str] = Field(default=None, max_length=2000)
    #: Move this answer to a different question when OCR mapped it wrongly.
    reassign_to_question_id: Optional[str] = None
